deploy:
	bash deploy.sh

logs-bot:
	tail -f /home/ubuntu/coreops.log

logs-dashboard:
	tail -f /home/ubuntu/coreops-dashboard.log

status:
	sudo systemctl status coreops coreops-dashboard nginx
