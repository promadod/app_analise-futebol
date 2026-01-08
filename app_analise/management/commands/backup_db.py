import os
import shutil
from datetime import datetime
from django.conf import settings
from django.core.management.base import BaseCommand

class Command(BaseCommand):
    help = 'Cria um backup diário do banco de dados SQLite.'

    def handle(self, *args, **options):
        # 1. Encontra o caminho do seu banco de dados (definido em settings.py)
        db_path = settings.DATABASES['default']['NAME']
        
        # 2. Define o nome do arquivo de banco de dados
        db_filename = os.path.basename(db_path) # Ex: 'dados_futebol.db'
        
        # 3. Define a pasta onde os backups serão salvos
        backup_dir = os.path.join(settings.BASE_DIR, 'backups')
        
        # 4. Define o nome do arquivo de backup (será sempre o mesmo para sobrescrever)
        backup_filename = f"{os.path.splitext(db_filename)[0]}_backup_diario.db"
        backup_filepath = os.path.join(backup_dir, backup_filename)

        try:
            # 5. Cria a pasta 'backups' se ela não existir
            os.makedirs(backup_dir, exist_ok=True)

            # 6. Copia o arquivo do banco de dados para o local de backup
            # shutil.copy() automaticamente sobrescreve o arquivo se ele já existir.
            shutil.copy(db_path, backup_filepath)
            
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            msg = f"Backup do banco de dados '{db_filename}' criado com sucesso em '{backup_filepath}' em {timestamp}."
            self.stdout.write(self.style.SUCCESS(msg))

        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Erro ao criar o backup: {e}"))