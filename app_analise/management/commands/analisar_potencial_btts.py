from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Q
from app_analise.models import Time, Jogo

def calcular_metricas_time(time, local):
    """
    Calcula as métricas ofensivas e defensivas de um time em casa ou fora.
    local: 'casa' ou 'fora'
    """
    if local == 'casa':
        jogos = Jogo.objects.filter(time_casa=time)
        campo_gols_feitos = 'placar_casa_total'
        campo_gols_sofridos = 'placar_fora_total'
        campo_chutes_gol = 'chutes_no_gol_casa_total'
    else: # fora
        jogos = Jogo.objects.filter(time_fora=time)
        campo_gols_feitos = 'placar_fora_total'
        campo_gols_sofridos = 'placar_casa_total'
        campo_chutes_gol = 'chutes_no_gol_fora_total'

    total_jogos = jogos.count()
    if total_jogos == 0:
        return None

    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()
    media_chutes_gol = jogos.aggregate(media=Avg(campo_chutes_gol))['media']

    return {
        'total_jogos': total_jogos,
        'pct_marcando': (jogos_marcando / total_jogos) * 100,
        'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100,
        'media_chutes_gol': media_chutes_gol
    }

class Command(BaseCommand):
    help = 'Analisa o potencial de "Ambos Marcam" para um confronto específico.'

    def add_arguments(self, parser):
        parser.add_argument('time_casa', type=str, help='Nome exato do time da casa.')
        parser.add_argument('time_visitante', type=str, help='Nome exato do time visitante.')

    def handle(self, *args, **options):
        nome_time_casa = options['time_casa']
        nome_time_visitante = options['time_visitante']

        try:
            time_casa = Time.objects.get(nome=nome_time_casa)
            time_visitante = Time.objects.get(nome=nome_time_visitante)
        except Time.DoesNotExist as e:
            self.stdout.write(self.style.ERROR(f"Erro: Time não encontrado. {e}"))
            return

        self.stdout.write(self.style.SUCCESS(f"\n--- Análise de Potencial BTTS para: {nome_time_casa} vs {nome_time_visitante} ---"))

        metricas_casa = calcular_metricas_time(time_casa, 'casa')
        metricas_visitante = calcular_metricas_time(time_visitante, 'fora')

        if not metricas_casa or not metricas_visitante:
            self.stdout.write(self.style.WARNING("Não há jogos suficientes para um dos times para realizar a análise."))
            return

        # --- Exibindo os Resultados ---
        self.stdout.write("\n" + "="*25 + " ESTATÍSTICAS " + "="*25)
        self.stdout.write(f"{'Métrica':<25} | {'Casa (' + nome_time_casa + ')':^20} | {'Fora (' + nome_time_visitante + ')':^20}")
        self.stdout.write("-"*68)
        
        self.stdout.write(f"{'% de Jogos Marcando':<25} | {metricas_casa['pct_marcando']:>19.2f}% | {metricas_visitante['pct_marcando']:>19.2f}%")
        self.stdout.write(f"{'% de Jogos Sofrendo Gol':<25} | {metricas_casa['pct_sofrendo']:>19.2f}% | {metricas_visitante['pct_sofrendo']:>19.2f}%")
        self.stdout.write(f"{'Média de Chutes no Gol':<25} | {metricas_casa['media_chutes_gol']:>20.2f} | {metricas_visitante['media_chutes_gol']:>20.2f}")
        self.stdout.write(f"{'Total de Jogos Anál.':<25} | {metricas_casa['total_jogos']:>20} | {metricas_visitante['total_jogos']:>20}")
        self.stdout.write("="*68)

        # --- Lógica de Decisão Simples ---
        potencial_ofensivo = metricas_casa['pct_marcando'] > 70 and metricas_visitante['pct_marcando'] > 60
        fragilidade_defensiva = metricas_casa['pct_sofrendo'] > 50 and metricas_visitante['pct_sofrendo'] > 60
        
        self.stdout.write("\n--- Conclusão Rápida ---")
        if potencial_ofensivo and fragilidade_defensiva:
            self.stdout.write(self.style.SUCCESS("ALTO POTENCIAL para Ambos Marcam: Ataques consistentes e defesas vulneráveis."))
        elif potencial_ofensivo:
            self.stdout.write(self.style.NOTICE("POTENCIAL MODERADO para Ambos Marcam: Ambos os ataques são consistentes."))
        elif fragilidade_defensiva:
            self.stdout.write(self.style.NOTICE("POTENCIAL MODERADO para Ambos Marcam: Ambas as defesas são vulneráveis."))
        else:
            self.stdout.write(self.style.WARNING("BAIXO POTENCIAL para Ambos Marcam: Pelo menos um dos times tem defesa sólida ou ataque inconsistente."))