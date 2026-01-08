from django.core.management.base import BaseCommand
from app_analise.models import Time, Jogo

def calcular_metricas_btts(time, local):
    """
    Calcula as métricas de frequência de marcar e sofrer gols.
    local: 'casa' ou 'fora'
    """
    if local == 'casa':
        jogos = Jogo.objects.filter(time_casa=time)
        campo_gols_feitos = 'placar_casa_total'
        campo_gols_sofridos = 'placar_fora_total'
    else: # fora
        jogos = Jogo.objects.filter(time_fora=time)
        campo_gols_feitos = 'placar_fora_total'
        campo_gols_sofridos = 'placar_casa_total'

    total_jogos = jogos.count()
    if total_jogos == 0:
        return {'pct_marcando': 0, 'pct_sofrendo': 0}

    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()

    return {
        'pct_marcando': (jogos_marcando / total_jogos) * 100,
        'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100
    }

class Command(BaseCommand):
    help = 'Calcula uma probabilidade ponderada de "Ambos Marcam" para um confronto.'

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

        self.stdout.write(self.style.SUCCESS(f"\n--- Análise de Probabilidade BTTS para: {nome_time_casa} vs {nome_time_visitante} ---"))

        # --- Etapa 1: Calcular as 4 métricas fundamentais ---
        metricas_casa = calcular_metricas_btts(time_casa, 'casa')
        metricas_visitante = calcular_metricas_btts(time_visitante, 'fora')

        p_casa_marca = metricas_casa['pct_marcando']
        p_casa_sofre = metricas_casa['pct_sofrendo']
        p_fora_marca = metricas_visitante['pct_marcando']
        p_fora_sofre = metricas_visitante['pct_sofrendo']

        # --- Etapa 2: Calcular a probabilidade final com pesos ---
        # Pesos (Ataque tem mais peso que defesa para BTTS):
        # 35% para a frequência de gols do time da casa
        # 35% para a frequência de gols do time visitante
        # 15% para a frequência que a defesa da casa é vazada
        # 15% para a frequência que a defesa visitante é vazada
        
        probabilidade_final = (p_casa_marca * 0.35) + \
                              (p_fora_marca * 0.35) + \
                              (p_casa_sofre * 0.15) + \
                              (p_fora_sofre * 0.15)
        
        # Ajuste para garantir que a probabilidade não passe de 100%
        probabilidade_final = min(probabilidade_final, 99.0)

        # --- Etapa 3: Exibir o resultado detalhado ---
        self.stdout.write("\n" + "="*25 + " MÉTRICAS BASE " + "="*25)
        self.stdout.write(f"{'Métrica':<25} | {'Casa (' + nome_time_casa + ')':^20} | {'Fora (' + nome_time_visitante + ')':^20}")
        self.stdout.write("-"*68)
        self.stdout.write(f"{'% de Jogos Marcando Gol':<25} | {p_casa_marca:>19.2f}% | {p_fora_marca:>19.2f}%")
        self.stdout.write(f"{'% de Jogos Sofrendo Gol':<25} | {p_casa_sofre:>19.2f}% | {p_fora_sofre:>19.2f}%")
        self.stdout.write("="*68)
        
        self.stdout.write("\n--- PROBABILIDADE CALCULADA ---")
        self.stdout.write(self.style.SUCCESS(f"Probabilidade Ponderada para 'Ambos Marcam (Sim)': {probabilidade_final:.2f}%"))