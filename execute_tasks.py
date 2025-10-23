#!/usr/bin/env python3
"""
Orchestrateur d'instructions distantes type Ansible maison.
Exécute des tâches YAML sur des serveurs distants via SSH.
"""

import logging
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import click
import paramiko
import yaml
from jinja2 import Environment, FileSystemLoader


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("main")


class SSHConnection:
    def __init__(self, host, port, username, password=None, key_file=None):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.key_file = key_file
        self.client = None

    def connect(self):
        try:
            self.client = paramiko.SSHClient()
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

            if self.key_file:
                self.client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.username,
                    key_filename=self.key_file,
                )
            else:
                self.client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.username,
                    password=self.password,
                )
            logger.info(f"Connexion à {self.host}:{self.port} réussie")
            return True
        except Exception as e:
            logger.error(f"Erreur de connexion à {self.host}:{self.port} : {e}")
            return False

    def execute_command(self, command):
        if not self.client:
            raise Exception("Pas de connexion SSH active")

        stdin, stdout, stderr = self.client.exec_command(command)
        exit_status = stdout.channel.recv_exit_status()

        return {
            "stdout": stdout.read().decode("utf-8").strip(),
            "stderr": stderr.read().decode("utf-8").strip(),
            "exit_code": exit_status,
        }

    def close(self):
        if self.client:
            self.client.close()
            self.client = None


class ModuleExecutor:
    def __init__(self, ssh_connection, hostname):
        self.ssh = ssh_connection
        self.hostname = hostname

    def execute_command(self, params):
        command = params.get("command", "")
        result = self.ssh.execute_command(command)

        if result["exit_code"] == 0:
            print(f"[{self.hostname}] ✅ Commande personnalisée exécutée : {command}")
            return True
        else:
            print(
                f"[{self.hostname}] ❌ Erreur commande : {result['stderr']}"
            )
            return False

    def execute_apt(self, params):
        name = params.get("name")
        state = params.get("state", "present")

        if state == "present":
            command = f"echo '{self.ssh.password}' | sudo -S apt-get install -y {name}"
            action = "installé"
        elif state == "absent":
            command = f"echo '{self.ssh.password}' | sudo -S apt-get remove -y {name}"
            action = "supprimé"
        else:
            print(f"[{self.hostname}] ❌ État inconnu pour apt : {state}")
            return False

        result = self.ssh.execute_command(command)

        if result["exit_code"] == 0:
            print(f"[{self.hostname}] ✅ Paquet '{name}' {action}")
            return True
        else:
            print(
                f"[{self.hostname}] ❌ Erreur apt ({name}) : {result['stderr']}"
            )
            return False

    def execute_sysctl(self, params):
        attribute = params.get("attribute")
        value = params.get("value")
        permanent = params.get("permanent", False)

        command = f"echo '{self.ssh.password}' | sudo -S sysctl -w {attribute}={value}"
        result = self.ssh.execute_command(command)

        if result["exit_code"] == 0:
            perm_status = "permanent" if permanent else "non permanent"
            print(
                f"[{self.hostname}] ✅ Paramètre système '{attribute}' = {value} ({perm_status})"
            )

            if permanent:
                config_command = f"echo '{self.ssh.password}' | sudo -S sh -c \"echo '{attribute}={value}' >> /etc/sysctl.conf\""
                self.ssh.execute_command(config_command)

            return True
        else:
            print(
                f"[{self.hostname}] ❌ Erreur sysctl ({attribute}) : {result['stderr']}"
            )
            return False

    def execute_service(self, params):
        name = params.get("name")
        state = params.get("state", "started")

        check_command = f"systemctl list-unit-files | grep -q '^{name}.service'"
        check_result = self.ssh.execute_command(check_command)

        if check_result["exit_code"] != 0:
            print(
                f"[{self.hostname}] ⚠️ Service '{name}' non installé (ignoré)"
            )
            return True 

        if state == "started":
            command = f"echo '{self.ssh.password}' | sudo -S systemctl start {name}"
            action = "démarré"
        elif state == "stopped":
            command = f"echo '{self.ssh.password}' | sudo -S systemctl stop {name}"
            action = "arrêté"
        elif state == "restarted":
            command = f"echo '{self.ssh.password}' | sudo -S systemctl restart {name}"
            action = "redémarré"
        else:
            print(f"[{self.hostname}] ❌ État inconnu pour service : {state}")
            return False

        result = self.ssh.execute_command(command)

        if result["exit_code"] == 0:
            print(f"[{self.hostname}] ✅ Service '{name}' {action}")
            return True
        else:
            print(
                f"[{self.hostname}] ❌ Erreur service ({name}) : {result['stderr']}"
            )
            return False

    def execute_copy(self, params):
        src = params.get("src")
        dest = params.get("dest")
        backup = params.get("backup", False)

        try:
            if not Path(src).exists():
                print(
                    f"[{self.hostname}] ⚠️ Fichier source '{src}' introuvable (ignoré)"
                )
                return True

            if backup:
                backup_command = f"[ -f {dest} ] && echo '{self.ssh.password}' | sudo -S cp {dest} {dest}.bak || true"
                self.ssh.execute_command(backup_command)

            sftp = self.ssh.client.open_sftp()
            sftp.put(src, dest)
            sftp.close()

            print(f"[{self.hostname}] ✅ Fichier {src} copié vers {dest}")
            return True
        except Exception as e:
            print(f"[{self.hostname}] ❌ Erreur copie fichier : {e}")
            return False

    def execute_template(self, params):
        """Module template : rendu de template Jinja2."""
        src = params.get("src")
        dest = params.get("dest")
        variables = params.get("vars", {})

        try:
            if not Path(src).exists():
                print(
                    f"[{self.hostname}] ⚠️ Template '{src}' introuvable (ignoré)"
                )
                return True

            template_dir = Path(src).parent
            template_name = Path(src).name

            env = Environment(loader=FileSystemLoader(template_dir or "."))
            template = env.get_template(template_name)

            rendered_content = template.render(**variables)

            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.tmp') as f:
                f.write(rendered_content)
                temp_file = f.name

            sftp = self.ssh.client.open_sftp()
            sftp.put(temp_file, dest)
            sftp.close()
            Path(temp_file).unlink()

            vars_str = ", ".join([f"{k}={v}" for k, v in variables.items()])
            print(
                f"[{self.hostname}] ✅ Template {src.replace('.j2', '')} appliqué avec les variables : {vars_str}"
            )
            return True
        except Exception as e:
            print(f"[{self.hostname}] ❌ Erreur template : {e}")
            return False

    def execute_module(self, module, params):
        module_map = {
            "command": self.execute_command,
            "apt": self.execute_apt,
            "sysctl": self.execute_sysctl,
            "service": self.execute_service,
            "copy": self.execute_copy,
            "template": self.execute_template,
        }

        if module not in module_map:
            print(f"[{self.hostname}] ❌ Module inconnu : {module}")
            return False

        return module_map[module](params)


def load_yaml_file(filepath):
    try:
        with open(filepath, "r") as f:
            return yaml.safe_load(f)
    except Exception as e:
        logger.error(f"Erreur lors du chargement de {filepath} : {e}")
        sys.exit(1)


def execute_tasks_for_host(hostname, host_config, tasks):
    ssh_address = host_config.get("ssh_address")
    ssh_port = host_config.get("ssh_port", 22)
    identifier = host_config.get("identifier", {})
    ssh_user = identifier.get("ssh_user")
    ssh_password = identifier.get("ssh_password")
    ssh_key = identifier.get("ssh_key")

    logger.info(f"Connexion à {hostname} ({ssh_address}:{ssh_port})")

    ssh_conn = SSHConnection(ssh_address, ssh_port, ssh_user, ssh_password, ssh_key)

    if not ssh_conn.connect():
        logger.error(f"Impossible de se connecter à {hostname}")
        return 0, len(tasks)

    executor = ModuleExecutor(ssh_conn, hostname)
    success_count = 0

    for task in tasks:
        module = task.get("module")
        params = task.get("params", {})

        if executor.execute_module(module, params):
            success_count += 1

    ssh_conn.close()
    logger.info(f"Fin de traitement pour {hostname}")

    return success_count, len(tasks)


@click.command()
@click.option(
    "-f",
    "--tasks-file",
    required=True
)
@click.option(
    "-i",
    "--inventory-file",
    required=True
)
def main(tasks_file, inventory_file):
    logger.info("Démarrage de l'orchestrateur")

    tasks = load_yaml_file(tasks_file)
    inventory = load_yaml_file(inventory_file)

    hosts = inventory.get("hosts", {})

    if not hosts:
        logger.error("Aucun hôte défini dans l'inventaire")
        sys.exit(1)

    results = {}
    for hostname, host_config in hosts.items():
        success, total = execute_tasks_for_host(hostname, host_config, tasks)
        results[hostname] = (success, total)

    print("\nRésumé :")
    for hostname, (success, total) in results.items():
        status = "✔️" if success == total else "⚠️"
        print(f" {status} {hostname} : {success} tâches réussies / {total}")

    logger.info("Traitement terminé")


if __name__ == "__main__":
    main()