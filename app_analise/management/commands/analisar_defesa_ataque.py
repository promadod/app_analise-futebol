import datetime
import openpyxl
from openpyxl.styles import PatternFill, Font
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db.models import F, Q, Count, Case, When, Sum, Avg
from app_analise.models import Jogo, Liga, Time
from django.core.exceptions import ObjectDoesNotExist

class Command(BaseCommand):
    help = 'Roda um backtest de BTTS-NÃO, comparando as Top Defesas (Casa) contra os Bottom Ataques (Fora).'

    def get_bottom_10_attacks(self, liga: Liga):
        """
        Calcula o ranking de piores ataques (fora) para todos os times de uma liga.
        """
        teams = Time.objects.filter(liga=liga)
        if not teams.exists():
            return []

        ataque_stats = [] # (team_id, media_gols_marcados_fora)

        for team in teams:
            # Calcular Média de Gols MARCADOS FORA
            away_stats = Jogo.objects.filter(time_fora=team).aggregate(
                total_jogos=Count('id'),
                gols_marcados=Sum('placar_fora_total') # Gols que o time de fora marcou
            )
            if away_stats['total_jogos'] > 0:
                media_ataque = Decimal(away_stats['gols_marcados']) / Decimal(away_stats['total_jogos'])
                ataque_stats.append((team.id, media_ataque))

        # Ordenar (menor média = pior ataque)
        ataque_stats.sort(key=lambda x: x[1]) 

        # Extrai apenas os IDs
        bottom_10_ataques_ids = [team_id for team_id, media in ataque_stats[:10]]
        
        return bottom_10_ataques_ids


    def handle(self, *args, **options):
        
        # --- 1. DEFINIÇÕES ---
        # Times fornecidos por você, baseados nos seus rankings
        TOP_DEFESAS_MAP = {
            1: ["flamengo", "bahia"],      # ID 1 = Serie A
            2: ["coritiba", "crb"]         # ID 2 = Serie B
        }

        # Definições de cor
        green_fill = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
        red_fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
        header_font = Font(bold=True)
        
        self.stdout.write(self.style.SUCCESS(
            f"--- Iniciando Backtest 'Defesa Forte vs Ataque Fraco' (Versão Corrigida) ---"
        ))

        # --- 2. PREPARAR O EXCEL ---
        wb = openpyxl.Workbook()
        wb.remove(wb.active) 
        stats_gerais = {'total_jogos': 0, 'total_acertos': 0}

        # --- 3. PROCESSAR CADA LIGA DO MAPA ---
        for liga_id, top_defesa_nomes in TOP_DEFESAS_MAP.items():
            try:
                liga = Liga.objects.get(id=liga_id)
            except Liga.DoesNotExist:
                self.stdout.write(self.style.WARNING(f"Liga com ID {liga_id} não encontrada. Pulando..."))
                continue
            
            self.stdout.write(self.style.NOTICE(f"\nAnalisando Liga: {liga.nome}"))

            # 3.1. Get Top Defesas (dos nomes fornecidos)
            top_defesas_ids = []
            for nome in top_defesa_nomes:
                try:
                    # Usar __icontains para ser flexível (ex: "flamengo" vs "Flamengo")
                    time_obj = Time.objects.get(liga=liga, nome__icontains=nome)
                    top_defesas_ids.append(time_obj.id)
                except (ObjectDoesNotExist, Exception):
                    self.stdout.write(self.style.WARNING(f"  AVISO: Time '{nome}' não encontrado na liga '{liga.nome}'."))
            
            if len(top_defesas_ids) != len(top_defesa_nomes):
                self.stdout.write(self.style.ERROR(f"  Nem todos os times de defesa foram encontrados para {liga.nome}. Pulando..."))
                continue
            
            # 3.2. Gerar o Ranking de Piores Ataques
            bottom_ataques_ids = self.get_bottom_10_attacks(liga)
            
            if not bottom_ataques_ids:
                self.stdout.write(self.style.WARNING(f"  Não foi possível gerar ranking de ataques para {liga.nome}. Pulando..."))
                continue
            
            # Log dos times encontrados
            top_defesas_nomes_log = list(Time.objects.filter(id__in=top_defesas_ids).values_list('nome', flat=True))
            self.stdout.write(f"  Melhores Defesas (Fornecidas): {', '.join(top_defesas_nomes_log)}")
            self.stdout.write(f"  Piores Ataques (Calculados): {len(bottom_ataques_ids)} times encontrados.")

            # 3.3. Encontrar todos os jogos que batem com nosso critério
            partidas_filtradas = Jogo.objects.filter(
                liga=liga,
                time_casa__id__in=top_defesas_ids,  # Um dos Top 2 Defesas jogando EM CASA
                time_fora__id__in=bottom_ataques_ids # Contra um dos Bottom 10 Ataques jogando FORA
            ).select_related('time_casa', 'time_fora').order_by('data')

            if not partidas_filtradas.exists():
                self.stdout.write(f"  Nenhum jogo encontrado para este cenário em {liga.nome}.")
                continue
            
            self.stdout.write(f"  {partidas_filtradas.count()} jogos encontrados para este cenário.")

            # 3.4. Criar a Aba do Excel e preencher
            nome_aba = ''.join(c for c in liga.nome if c.isalnum())[:31]
            ws = wb.create_sheet(title=nome_aba)
            
            headers = ['Data', 'Jogo', 'Placar Final', 'Resultado (BTTS-NÃO)']
            ws.append(headers)
            for cell in ws[1]:
                cell.font = header_font

            for partida in partidas_filtradas:
                stats_gerais['total_jogos'] += 1
                
                # A lógica do BTTS-NÃO
                foi_btts_no = not (partida.placar_casa_total > 0 and partida.placar_fora_total > 0)
                resultado_str = "ACERTO" if foi_btts_no else "ERRO"
                
                if foi_btts_no:
                    stats_gerais['total_acertos'] += 1
                
                linha_dados = [
                    partida.data.strftime('%d/%m/%Y'),
                    f"{partida.time_casa.nome} vs {partida.time_fora.nome}",
                    f"{partida.placar_casa_total}x{partida.placar_fora_total}",
                    resultado_str
                ]
                ws.append(linha_dados)
                
                cell_resultado = ws[f'D{ws.max_row}']
                if foi_btts_no:
                    cell_resultado.fill = green_fill
                else:
                    cell_resultado.fill = red_fill

            # Auto-ajuste das colunas
            for col in ws.columns:
                max_length = 0
                column = col[0].column_letter
                for cell in col:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(cell.value)
                    except:
                        pass
                adjusted_width = (max_length + 2)
                ws.column_dimensions[column].width = adjusted_width

        # --- 4. SALVAR ARQUIVO E MOSTRAR RESUMO ---
        if stats_gerais['total_jogos'] == 0:
            self.stdout.write(self.style.ERROR("\nNenhum jogo encontrado para esta estratégia em nenhuma liga."))
            return
            
        nome_arquivo = f"backtest_btts_nao_defxatk_{datetime.date.today().strftime('%Y%m%d')}.xlsx"
        wb.save(nome_arquivo)

        taxa_acerto = (stats_gerais['total_acertos'] / stats_gerais['total_jogos']) * 100

        self.stdout.write(self.style.SUCCESS("\n--- Backtest Concluído ---"))
        self.stdout.write(f"Ligas Analisadas: {', '.join(TOP_DEFESAS_MAP.keys())} (IDs: {list(TOP_DEFESAS_MAP.keys())})")
        self.stdout.write(f"Total de Oportunidades Encontradas: {stats_gerais['total_jogos']}")
        self.stdout.write(f"Total de Acertos (BTTS-NÃO): {stats_gerais['total_acertos']}")
        self.stdout.write(self.style.WARNING(f"Taxa de Acerto: {taxa_acerto:.2f}%"))
        self.stdout.write(self.style.SUCCESS(f"\nArquivo Excel '{nome_arquivo}' salvo com sucesso."))