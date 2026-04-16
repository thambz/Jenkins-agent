"""
main.py — Entrypoint for Jenkins GChat Agent (EC2)
"""
import uvicorn
from gchat_bot import app
from config.settings import settings
from utils.logger import logger

if __name__ == "__main__":
    logger.info(
        "Starting Jenkins GChat Agent",
        host=settings.app_host,
        port=settings.app_port,
        environment=settings.environment,
    )
    uvicorn.run(
        app,
        host=settings.app_host,
        port=settings.app_port,
        log_level=settings.log_level.lower(),
    )
