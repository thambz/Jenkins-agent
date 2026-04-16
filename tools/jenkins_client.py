"""
tools/jenkins_client.py
Jenkins REST client using api4jenkins (Python 3.11 compatible).
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

import httpx
from api4jenkins import Jenkins
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings
from utils.logger import logger


class JenkinsClient:

    def __init__(self):
        self._jenkins = Jenkins(
            settings.jenkins_base_url,
            auth=(settings.jenkins_user, settings.jenkins_api_token),
        )
        self._http = httpx.Client(
            auth=(settings.jenkins_user, settings.jenkins_api_token),
            timeout=60,
        )
        self._crumb: Optional[Dict[str, str]] = None

    def _get_crumb(self) -> Dict[str, str]:
        if not settings.jenkins_crumb_enabled:
            return {}
        if self._crumb:
            return self._crumb
        resp = self._http.get(f"{settings.jenkins_base_url}/crumbIssuer/api/json")
        resp.raise_for_status()
        data = resp.json()
        self._crumb = {data["crumbRequestField"]: data["crumb"]}
        return self._crumb

    def _post(self, path: str, **kwargs) -> httpx.Response:
        headers = {**self._get_crumb(), **(kwargs.pop("headers", {}))}
        resp = self._http.post(
            f"{settings.jenkins_base_url}{path}",
            headers=headers,
            **kwargs,
        )
        resp.raise_for_status()
        return resp

    def _get_json(self, path: str) -> Dict[str, Any]:
        resp = self._http.get(f"{settings.jenkins_base_url}{path}")
        resp.raise_for_status()
        return resp.json()

    def trigger_job(self, job_name: str, parameters: Optional[Dict] = None) -> int:
        logger.info("Triggering job", job=job_name)
        if parameters:
            resp = self._post(f"/job/{job_name}/buildWithParameters", params=parameters)
        else:
            resp = self._post(f"/job/{job_name}/build")
        # Queue ID from Location header
        location = resp.headers.get("Location", "")
        try:
            queue_id = int(location.rstrip("/").split("/")[-1])
        except (ValueError, IndexError):
            queue_id = None
        logger.info("Job queued", job=job_name, queue_id=queue_id)
        return queue_id

    def get_queue_item(self, queue_id: int) -> Dict[str, Any]:
        for _ in range(15):
            data = self._get_json(f"/queue/item/{queue_id}/api/json")
            if "executable" in data:
                return data
            time.sleep(2)
        raise TimeoutError(f"Job never left queue (queue_id={queue_id})")

    def get_build_info(self, job_name: str, build_number: int) -> Dict[str, Any]:
        return self._get_json(f"/job/{job_name}/{build_number}/api/json")

    def stop_build(self, job_name: str, build_number: int) -> bool:
        try:
            self._post(f"/job/{job_name}/{build_number}/stop")
            return True
        except Exception as exc:
            logger.error("Stop failed", job=job_name, error=str(exc))
            return False

    def get_build_status(self, job_name: str, build_number: int) -> str:
        info = self.get_build_info(job_name, build_number)
        if info.get("building"):
            return "RUNNING"
        return info.get("result") or "UNKNOWN"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=10))
    def get_build_log(self, job_name: str, build_number: int) -> str:
        resp = self._http.get(
            f"{settings.jenkins_base_url}/job/{job_name}/{build_number}/consoleText"
        )
        resp.raise_for_status()
        lines = resp.text.splitlines()
        if len(lines) > settings.max_log_lines:
            lines = lines[-settings.max_log_lines:]
        return "\n".join(lines)

    def list_jobs(self) -> List[Dict[str, Any]]:
        data = self._get_json("/api/json?tree=jobs[name,url,color]")
        return data.get("jobs", [])

    def get_job_info(self, job_name: str) -> Dict[str, Any]:
        return self._get_json(f"/job/{job_name}/api/json")

    def get_last_build_number(self, job_name: str) -> Optional[int]:
        info = self.get_job_info(job_name)
        last = info.get("lastBuild")
        return last["number"] if last else None

    def get_job_config(self, job_name: str) -> str:
        resp = self._http.get(f"{settings.jenkins_base_url}/job/{job_name}/config.xml")
        resp.raise_for_status()
        return resp.text

    def update_job_config(self, job_name: str, config_xml: str) -> bool:
        try:
            headers = {**self._get_crumb(), "Content-Type": "application/xml"}
            resp = self._http.post(
                f"{settings.jenkins_base_url}/job/{job_name}/config.xml",
                headers=headers,
                content=config_xml.encode("utf-8"),
            )
            resp.raise_for_status()
            return True
        except Exception as exc:
            logger.error("Config update failed", job=job_name, error=str(exc))
            return False

    def get_jenkinsfile(self, job_name: str) -> Dict[str, Any]:
        """
        Extract the inline Jenkinsfile (scripted or declarative) from job config.
        Returns: {"source": "inline"|"scm"|"unknown", "content": str, "raw_config": str}
        """
        config = self.get_job_config(job_name)

        # Case 1: Inline pipeline (both scripted and declarative)
        # Stored as: <definition class="...CpsFlowDefinition"><script>...</script>
        m = re.search(
            r'<definition[^>]*CpsFlowDefinition[^>]*>.*?<script>(.*?)</script>',
            config,
            flags=re.DOTALL,
        )
        if m:
            content = self._unescape_xml(m.group(1))
            return {"source": "inline", "content": content, "raw_config": config}

        # Case 2: Pipeline from SCM (Jenkinsfile in Git)
        if "CpsScmFlowDefinition" in config:
            return {"source": "scm", "content": "", "raw_config": config}

        # Case 3: Freestyle or unknown
        return {"source": "unknown", "content": "", "raw_config": config}

    @staticmethod
    def _unescape_xml(text: str) -> str:
        return (
            text.replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", '"')
                .replace("&apos;", "'")
                .replace("&amp;", "&")
        )

    @staticmethod
    def _escape_xml(text: str) -> str:
        return (
            text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;")
                .replace("'", "&apos;")
        )

    def apply_jenkinsfile_patch(self, job_name: str, new_jenkinsfile: str) -> bool:
        """
        Replace the inline Jenkinsfile in the job config.
        Works for BOTH scripted and declarative pipelines (both use <script> inline).
        Does NOT support SCM-based pipelines (Jenkinsfile stored in Git).
        """
        info = self.get_jenkinsfile(job_name)
        if info["source"] == "scm":
            logger.error(
                "Cannot patch SCM pipeline — Jenkinsfile lives in Git, not job config",
                job=job_name,
            )
            return False
        if info["source"] != "inline":
            logger.error("Job has no inline pipeline to patch", job=job_name)
            return False

        config = info["raw_config"]
        escaped = self._escape_xml(new_jenkinsfile)

        # Replace only the <script> block inside CpsFlowDefinition
        patched = re.sub(
            r'(<definition[^>]*CpsFlowDefinition[^>]*>.*?<script>)(.*?)(</script>)',
            lambda m: m.group(1) + escaped + m.group(3),
            config,
            flags=re.DOTALL,
            count=1,
        )
        if patched == config:
            logger.error("Patch regex did not match", job=job_name)
            return False
        return self.update_job_config(job_name, patched)

    def wait_for_build(self, job_name: str, build_number: int, poll_interval: int = 10) -> str:
        deadline = time.time() + settings.job_timeout_seconds
        while time.time() < deadline:
            status = self.get_build_status(job_name, build_number)
            if status != "RUNNING":
                return status
            time.sleep(poll_interval)
        return "TIMEOUT"


jenkins_client = JenkinsClient()
