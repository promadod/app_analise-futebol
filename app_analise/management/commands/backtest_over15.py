import datetime
import openpyxl
from openpyxl.styles import PatternFill, Font
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db.models import F, Q, Count, Case, When, Sum
from app_analise.models import Jogo, Liga, Time

# --- FUNÇÕES AUXILIARES DE ESTATÍSTICAS ---

def get_btts_stats(time: Time, data_limite: datetime.date, min_games: int):
    """
    Calcula a frequência de BTTS (Ambos Marcam) para um time ANTES de uma data.
    """
    
    # 1. Estatísticas como Time da Casa
    jogos_casa = Jogo.objects.filter(
        time_casa=time,
        data__lt=data_limite
    ).aggregate(
        total_jogos=Count('id'),
        # --- LÓGICA BTTS ---
        # Conta jogos onde AMBOS os placares foram maiores que zero
        btts_count=Count(
            Case(When(Q(placar_casa_total__gt=0) & Q(placar_fora_total__gt=0), then=1))
        )
        # --- FIM DA LÓGICA ---
    )
    
    freq_casa = (Decimal(jogos_casa['btts_count']) / Decimal(jogos_casa['total_jogos'])) * 100 \
                if jogos_casa['total_jogos'] >= min_games else Decimal(0.0)

    # 2. Estatísticas como Time de Fora
    jogos_fora = Jogo.objects.filter(
        time_fora=time,
        data__lt=data_limite
    ).aggregate(
        total_jogos=Count('id'),
        # --- LÓGICA BTTS ---
        btts_count=Count(
            Case(When(Q(placar_casa_total__gt=0) & Q(placar_fora_total__gt=0), then=1))
        )
        # --- FIM DA LÓGICA ---
    )
    
    freq_fora = (Decimal(jogos_fora['btts_count']) / Decimal(jogos_fora['total_jogos'])) * 100 \
                if jogos_fora['total_jogos'] >= min_games else Decimal(0.0)

    return {
        "freq_casa": round(freq_casa, 2), 
        "jogos_casa": jogos_casa['total_jogos']
    }, {
        "freq_fora": round(freq_fora, 2),
        "jogos_fora": jogos_fora['total_jogos']
    }

def get_total_goals_stats(time: Time, data_limite: datetime.date):
    """
    Calcula o total de Gols Pro (GP) e Gols Contra (GC) de um time
    em todos os jogos ATÉ a data limite. (Esta função não muda)
    """
    # Gols Pro (GP)
    gp_casa_agg = Jogo.objects.filter(time_casa=time, data__lt=data_limite).aggregate(Sum('placar_casa_total'))
    gp_fora_agg = Jogo.objects.filter(time_fora=time, data__lt=data_limite).aggregate(Sum('placar_fora_total'))
    
    total_gp = (gp_casa_agg['placar_casa_total__sum'] or 0) + (gp_fora_agg['placar_fora_total__sum'] or 0)

    # Gols Contra (GC)
    gc_casa_agg = Jogo.objects.filter(time_casa=time, data__lt=data_limite).aggregate(Sum('placar_fora_total'))
    gc_fora_agg = Jogo.objects.filter(time_fora=time, data__lt=data_limite).aggregate(Sum('placar_casa_total'))

    total_gc = (gc_casa_agg['placar_fora_total__sum'] or 0) + (gc_fora_agg['placar_casa_total__sum'] or 0)

    return {
        'gp': total_gp,
        'gc': total_gc,
        'gp_gc_total': total_gp + total_gc
    }


class Command(BaseCommand):
    help = 'Roda um backtest da estratégia BTTS (Ambos Marcam) com formatação de cores.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--prob', type=float, default=70.0,
            help='Probabilidade mínima (ex: 70) para CALCULAR A TAXA DE ACERTO. O Excel mostrará todos.'
        )
        parser.add_argument(
            '--min_games', type=int, default=5,
            help='Número mínimo de jogos em casa/fora para que um time seja considerado.'
        )

    def handle(self, *args, **options):
        # --- 1. DEFINIÇÕES ---
        prob_threshold = Decimal(options['prob']) 
        min_games_stats = options['min_games']
        
        data_inicio = datetime.date(2025, 9, 1)
        data_fim = datetime.date.today() 

        # Definições de cor
        green_fill = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
        red_fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
        blue_fill = PatternFill(start_color="DDEBF7", end_color="DDEBF7", fill_type="solid")
        header_font = Font(bold=True)

        self.stdout.write(self.style.SUCCESS(
            f"--- Iniciando Backtest BTTS (com Cores) ---"
        ))
        self.stdout.write(f"Período: {data_inicio.strftime('%d/%m/%Y')} até {data_fim.strftime('%d/%m/%Y')}")
        self.stdout.write(f"Prob. Mínima (Cálculo Taxa Acerto): {prob_threshold}%")
        self.stdout.write(f"Regra de Cor (Prob): Verde >= 70% | Vermelho < 70%")
        
        # --- 2. IDENTIFICAR "TIMES AZUIS" (GP+GC >= 78) ---
        self.stdout.write(self.style.NOTICE(f"\nCalculando 'Times Azuis' (GP+GC >= 78 até {data_fim.strftime('%d/%m/%Y')})..."))
        times_azuis = set() 
        for time in Time.objects.all():
            stats_gols = get_total_goals_stats(time, data_fim)
            if stats_gols['gp_gc_total'] >= 78:
                times_azuis.add(time.id)
        
        self.stdout.write(self.style.NOTICE(f"Encontrados {len(times_azuis)} times 'Azuis'.\n"))
        
        # --- 3. BUSCAR JOGOS DO PERÍODO ---
        jogos_do_periodo = Jogo.objects.filter(
            data__gte=data_inicio,
            data__lte=data_fim
        ).select_related('liga', 'time_casa', 'time_fora').order_by('liga', 'data')

        if not jogos_do_periodo.exists():
            self.stdout.write(self.style.WARNING("Nenhum jogo encontrado no período."))
            return

        # --- 4. PREPARAR O EXCEL ---
        wb = openpyxl.Workbook()
        wb.remove(wb.active) 
        resultados_por_liga = {}
        
        total_jogos_analisados = 0
        total_oportunidades_no_threshold = 0 
        total_acertos_no_threshold = 0     

        # --- 5. PROCESSAR CADA JOGO ---
        for jogo in jogos_do_periodo:
            total_jogos_analisados += 1
            
            nome_liga = jogo.liga.nome
            if nome_liga not in resultados_por_liga:
                resultados_por_liga[nome_liga] = []
                resultados_por_liga[nome_liga].append([
                    'Data', 'Jogo', 'Freq. BTTS (Casa)', 'Freq. BTTS (Fora)', 
                    'Prob. Média BTTS', 'Placar Final', 'Resultado', 'Acerto', 'IS_AZUL'
                ])

            # --- MUDANÇA AQUI: Chamando a nova função ---
            stats_casa, _ = get_btts_stats(jogo.time_casa, jogo.data, min_games_stats)
            _, stats_fora = get_btts_stats(jogo.time_fora, jogo.data, min_games_stats)
            # --- FIM DA MUDANÇA ---

            if stats_casa['jogos_casa'] < min_games_stats or stats_fora['jogos_fora'] < min_games_stats:
                continue

            prob_media = (stats_casa['freq_casa'] + stats_fora['freq_fora']) / 2
            
            resultado_real = f"{jogo.placar_casa_total}-{jogo.placar_fora_total}"
            
            # --- MUDANÇA AQUI: Lógica de acerto do BTTS ---
            acerto = (jogo.placar_casa_total > 0 and jogo.placar_fora_total > 0)
            
            if prob_media >= prob_threshold:
                total_oportunidades_no_threshold += 1
                if acerto:
                    total_acertos_no_threshold += 1
            
            is_azul_jogo = (jogo.time_casa.id in times_azuis) or (jogo.time_fora.id in times_azuis)

            resultados_por_liga[nome_liga].append([
                jogo.data.strftime('%d/%m/%Y'),
                f"{jogo.time_casa.nome} vs {jogo.time_fora.nome}",
                f"{stats_casa['freq_casa']}% ({stats_casa['jogos_casa']}j)",
                f"{stats_fora['freq_fora']}% ({stats_fora['jogos_fora']}j)",
                f"{prob_media:.2f}%", 
                resultado_real,
                "BTTS", # <-- Mudança de Rótulo
                "SIM" if acerto else "NÃO",
                is_azul_jogo 
            ])

        # --- 6. MONTAR O ARQUIVO EXCEL ---
        for liga, linhas in resultados_por_liga.items():
            nome_aba = ''.join(c for c in liga if c.isalnum())[:31] 
            ws = wb.create_sheet(title=nome_aba)
            
            for row_idx, row_data in enumerate(linhas, 1):
                ws.append(row_data)
                
                if row_idx == 1: 
                    for cell in ws[row_idx]:
                        cell.font = header_font
                else: 
                    prob_cell = ws[f'E{row_idx}']
                    prob_value_num = Decimal(row_data[4].replace('%', '')) 
                    
                    if prob_value_num >= 70:
                        prob_cell.fill = green_fill
                    else:
                        prob_cell.fill = red_fill

                    is_azul = row_data[8] 
                    if is_azul:
                        ws[f'B{row_idx}'].fill = blue_fill
            
            for col_idx, col in enumerate(ws.columns, 1):
                if col_idx == 9: 
                    ws.column_dimensions[col[0].column_letter].hidden = True
                    continue 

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

        # --- 7. SALVAR ARQUIVO E MOSTRAR RESUMO ---
        nome_arquivo = f"backtest_btts_completo_{data_fim.strftime('%Y%m%d')}.xlsx"
        wb.save(nome_arquivo)

        taxa_acerto = (total_acertos_no_threshold / total_oportunidades_no_threshold) * 100 \
                      if total_oportunidades_no_threshold > 0 else 0

        self.stdout.write(self.style.SUCCESS("\n--- Backtest BTTS Concluído ---"))
        self.stdout.write(f"Total de Jogos Analisados (com stats mín.): {total_jogos_analisados}")
        self.stdout.write(f"\n--- Estatísticas do Filtro (Prob >= {prob_threshold}%) ---")
        self.stdout.write(f"Total de Oportunidades no Filtro: {total_oportunidades_no_threshold}")
        self.stdout.write(f"Total de Acertos no Filtro: {total_acertos_no_threshold}")
        self.stdout.write(self.style.WARNING(f"Taxa de Acerto (do Filtro): {taxa_acerto:.2f}%"))
        self.stdout.write(self.style.SUCCESS(f"\nArquivo Excel '{nome_arquivo}' salvo com todos os jogos."))
        self.stdout.write(self.style.NOTICE("O arquivo Excel contém a formatação de cor (Azul, Verde, Vermelho) solicitada."))