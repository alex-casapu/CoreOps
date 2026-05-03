#!/bin/bash
# Installa le dipendenze della dashboard nel venv del progetto
VENV=../.venv
$VENV/bin/pip install -r requirements.txt
echo "Dashboard dependencies installed."
