#!/bin/bash
# deploy.sh — Run this on your EC2 to setup everything

set -e

echo "=== Installing Docker ==="
sudo yum update -y
sudo yum install -y docker unzip
sudo service docker start
sudo usermod -aG docker ec2-user

echo "=== Installing Docker Compose ==="
sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" \
  -o /usr/local/bin/docker-compose
sudo chmod +x /usr/local/bin/docker-compose

echo "=== Opening port 3000 ==="
sudo iptables -I INPUT -p tcp --dport 3000 -j ACCEPT

echo "=== Starting bot ==="
cp .env.example .env
echo ""
echo "✅ Done! Now edit .env with your values:"
echo "   nano .env"
echo ""
echo "Then run:"
echo "   docker-compose up -d"
echo ""
echo "Test health:"
echo "   curl http://$(curl -s ifconfig.me):3000/health"
