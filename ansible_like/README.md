# Projet Ansible - Gestion automatisée des tâches

## 📌 Description
Ce projet fournit un ensemble de scripts et de fichiers Ansible permettant d'automatiser l'exécution de tâches sur des serveurs distants.  
Il repose sur **Python**, **Paramiko**, **Jinja2** et **Ansible** pour déployer, configurer et gérer des environnements de manière reproductible.

## ⚙️ Prérequis
- Python 3.10+
- Dépendances Python :
  ```bash
  pip install -r requirements.txt
  ```
  *(ou bien installez manuellement : `paramiko`, `jinja2`, `click`, `pyyaml`)*

## Installation
1. Clonez ce dépôt :
   ```bash
   git clone https://github.com/votre-compte/projet-ansible.git
   cd projet-ansible
   ```

2. Configurez votre inventaire (`inventory.yml`) avec vos hôtes distants.

3. Adaptez vos tâches dans `todos.yml` et vos templates dans `default.conf.j2`.

## Utilisation
Exécutez simplement le script Python :  
```bash
python execute_tasks.py -f todos.yml -i inventory.yml
```

Exemple :
```bash
python execute_tasks.py -f todos.yml -i inventory.yml --user admin --key ~/.ssh/id_rsa
```
