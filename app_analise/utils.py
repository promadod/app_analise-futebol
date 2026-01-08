from .models import AnaliseTime, Jogo
from django.db.models import Sum

def calcular_probabilidades_jogo(jogo_obj):
    """
    Recebe um objeto 'Jogo' e retorna um dicionário com todas as probabilidades calculadas
    para essa partida, baseado na lógica do painel de análise.
    """
    try:
        time_a = jogo_obj.time_casa
        time_b = jogo_obj.time_fora
        
        analise_a = AnaliseTime.objects.get(time=time_a)
        analise_b = AnaliseTime.objects.get(time=time_b)
        
        
        def calcular_medias_sofridas(time_analise, local):
            jogos = Jogo.objects.filter(time_casa=time_analise.time) if local == 'casa' else Jogo.objects.filter(time_fora=time_analise.time)
            jogos_count = time_analise.jogos_casa if local == 'casa' else time_analise.jogos_fora
            
            medias = {}
            campos_map = {
                'gols': {'casa': 'placar_fora', 'fora': 'placar_casa'}, 'finalizacoes': {'casa': 'finalizacao_fora', 'fora': 'finalizacao_casa'},
                'chutes': {'casa': 'chutes_no_gol_fora', 'fora': 'chutes_no_gol_casa'}, 'escanteios': {'casa': 'escanteios_fora', 'fora': 'escanteios_casa'},
                'cartoes': {'casa': 'cartoes_amarelos_fora', 'fora': 'cartoes_amarelos_casa'}
            }
            for stat, field in campos_map.items():
                base_field = field[local]
                total_1t = jogos.aggregate(soma=Sum(f'{base_field}_1t'))['soma'] or 0
                total_2t = jogos.aggregate(soma=Sum(f'{base_field}_2t'))['soma'] or 0
                total_geral = total_1t + total_2t
                medias[f'{stat}_1t'] = total_1t / jogos_count if jogos_count > 0 else 0
                medias[f'{stat}_2t'] = total_2t / jogos_count if jogos_count > 0 else 0
                medias[f'{stat}_total'] = total_geral / jogos_count if jogos_count > 0 else 0
            return medias

        medias_sofridas_a = calcular_medias_sofridas(analise_a, 'casa')
        medias_sofridas_b = calcular_medias_sofridas(analise_b, 'fora')

        # --- Cálculos das Probabilidades ---
        xg_a = (analise_a.media_placar_casa_total + medias_sofridas_b.get('gols_total', 0)) / 2
        xg_b = (analise_b.media_placar_fora_total + medias_sofridas_a.get('gols_total', 0)) / 2
        xg_total_xg = xg_a + xg_b

        potencial_gols_4f = (analise_a.media_placar_casa_total + medias_sofridas_a.get('gols_total', 0) + analise_b.media_placar_fora_total + medias_sofridas_b.get('gols_total', 0))
        potencial_btts = analise_a.media_placar_casa_total + analise_b.media_placar_fora_total
        potencial_btts_1t = analise_a.media_placar_casa_1t + analise_b.media_placar_fora_1t
        potencial_btts_2t = analise_a.media_placar_casa_2t + analise_b.media_placar_fora_2t
        
        total_finalizacoes = analise_a.media_finalizacao_casa_total + analise_b.media_finalizacao_fora_total
        total_escanteios = analise_a.media_escanteios_casa_total + analise_b.media_escanteios_fora_total
        total_chutes = analise_a.media_chutes_no_gol_casa_total + analise_b.media_chutes_no_gol_fora_total
        total_cartoes = analise_a.media_cartoes_amarelos_casa_total + analise_b.media_cartoes_amarelos_fora_total
        
        potencial_gols_1T = (analise_a.media_placar_casa_1t + medias_sofridas_a.get('gols_1t', 0) + analise_b.media_placar_fora_1t + medias_sofridas_b.get('gols_1t', 0))
        potencial_gols_2T = (analise_a.media_placar_casa_2t + medias_sofridas_a.get('gols_2t', 0) + analise_b.media_placar_fora_2t + medias_sofridas_b.get('gols_2t', 0))
        
        # --- CÁLCULOS DE GOLS SOFRIDOS CORRIGIDOS ---
        potencial_gols_sofridos_total = medias_sofridas_a.get('gols_total', 0) + medias_sofridas_b.get('gols_total', 0)
        potencial_gols_sofridos_1t = medias_sofridas_a.get('gols_1t', 0) + medias_sofridas_b.get('gols_1t', 0)
        potencial_gols_sofridos_2t = medias_sofridas_a.get('gols_2t', 0) + medias_sofridas_b.get('gols_2t', 0)
        
        total_finalizacoes_1T = analise_a.media_finalizacao_casa_1t + analise_b.media_finalizacao_fora_1t
        total_finalizacoes_2T = analise_a.media_finalizacao_casa_2t + analise_b.media_finalizacao_fora_2t
        total_chutes_1T = analise_a.media_chutes_no_gol_casa_1t + analise_b.media_chutes_no_gol_fora_1t
        total_chutes_2T = analise_a.media_chutes_no_gol_casa_2t + analise_b.media_chutes_no_gol_fora_2t
        total_escanteios_1T = analise_a.media_escanteios_casa_1t + analise_b.media_escanteios_fora_1t
        total_escanteios_2T = analise_a.media_escanteios_casa_2t + analise_b.media_escanteios_fora_2t
        total_cartoes_1T = analise_a.media_cartoes_amarelos_casa_1t + analise_b.media_cartoes_amarelos_fora_1t
        total_cartoes_2T = analise_a.media_cartoes_amarelos_casa_2t + analise_b.media_cartoes_amarelos_fora_2t

        # --- Dicionário Final de Probabilidades ---
        todas_as_probabilidades = {
            # Gols (Lógica 4 Fatores)
            "Mais de 0.5 Gols (4F)": min(98, int(potencial_gols_4f * 25)),
            "Mais de 1.5 Gols (4F)": min(95, int(potencial_gols_4f * 20)),
            "Mais de 2.5 Gols (4F)": min(95, int(potencial_gols_4f * 15)),
            "Ambos Marcam (Sim) (4F)": min(95, int(potencial_btts * 35)),
            # Gols (Lógica xG)
            "Mais de 0.5 Gols (xG)": min(98, int(xg_total_xg * 40)),
            "Mais de 1.5 Gols (xG)": min(95, int(xg_total_xg * 30)),
            "Mais de 2.5 Gols (xG)": min(95, int(xg_total_xg * 22)),
            "Ambos Marcam (Sim) (xG)": min(95, int((xg_a / (xg_total_xg + 0.01)) * (xg_b / (xg_total_xg + 0.01)) * 200)),
            "Ambos Marcam (Sim) (1T)": min(95, int(potencial_btts_1t * 40)),
            "Ambos Marcam (Sim) (2T)": min(95, int(potencial_btts_2t * 35)),
            # Finalizações e Chutes (Total)
            "Mais de 22.5 Finalizações": min(95, int(total_finalizacoes * 3)),
            "Mais de 24.5 Finalizações": min(95, int(total_finalizacoes * 2.5)),
            "Mais de 7.5 Chutes no Gol": min(95, int(total_chutes * 9)),
            "Mais de 8.5 Chutes no Gol": min(95, int(total_chutes * 8)),
            # Escanteios e Cartões (Total)
            "Mais de 8.5 Escanteios": min(95, int(total_escanteios * 7)),
            "Mais de 9.5 Escanteios": min(95, int(total_escanteios * 6)),
            "Mais de 3.5 Cartões": min(95, int(total_cartoes * 18)),
            "Mais de 4.5 Cartões": min(95, int(total_cartoes * 15)),
            # Gols (1º Tempo)
            "Mais de 0.5 Gols (1T)": min(98, int(potencial_gols_1T * 55)),
            "Mais de 1.5 Gols (1T)": min(95, int(potencial_gols_1T * 20)),
            # Gols (2º Tempo)
            "Mais de 0.5 Gols (2T)": min(98, int(potencial_gols_2T * 50)),
            "Mais de 1.5 Gols (2T)": min(95, int(potencial_gols_2T * 25)),
            # Gols Sofridos (Total, 1T, 2T)
            "Mais de 0.5 Gols Sofridos (Total)": min(98, int(potencial_gols_sofridos_total * 40)),
            "Mais de 1.5 Gols Sofridos (Total)": min(95, int(potencial_gols_sofridos_total * 30)),
            "Mais de 0.5 Gols Sofridos (1T)": min(98, int(potencial_gols_sofridos_1t * 50)),
            "Mais de 0.5 Gols Sofridos (2T)": min(98, int(potencial_gols_sofridos_2t * 45)),
            # Finalizações (Por Tempo)
            "Mais de 4.5 Finalizações (1T)": min(95, int(total_finalizacoes_1T * 8)),
            "Mais de 5.5 Finalizações (1T)": min(95, int(total_finalizacoes_1T * 6)),
            "Mais de 5.5 Finalizações (2T)": min(95, int(total_finalizacoes_2T * 7)),
            "Mais de 6.5 Finalizações (2T)": min(95, int(total_finalizacoes_2T * 5)),
            # Chutes no Gol (Por Tempo)
            "Mais de 1.5 Chutes no Gol (1T)": min(95, int(total_chutes_1T * 25)),
            "Mais de 2.5 Chutes no Gol (1T)": min(95, int(total_chutes_1T * 15)),
            "Mais de 2.5 Chutes no Gol (2T)": min(95, int(total_chutes_2T * 20)),
            "Mais de 3.5 Chutes no Gol (2T)": min(95, int(total_chutes_2T * 12)),
            # Escanteios (Por Tempo)
            "Mais de 3.5 Escanteios (1T)": min(95, int(total_escanteios_1T * 12)),
            "Mais de 4.5 Escanteios (1T)": min(95, int(total_escanteios_1T * 10)),
            "Mais de 4.5 Escanteios (2T)": min(95, int(total_escanteios_2T * 10)),
            "Mais de 5.5 Escanteios (2T)": min(95, int(total_escanteios_2T * 8)),
            # Cartões (Por Tempo)
            "Mais de 1.5 Cartões (1T)": min(95, int(total_cartoes_1T * 30)),
            "Mais de 2.5 Cartões (1T)": min(95, int(total_cartoes_1T * 18)),
            "Mais de 1.5 Cartões (2T)": min(95, int(total_cartoes_2T * 28)),
            "Mais de 2.5 Cartões (2T)": min(95, int(total_cartoes_2T * 15)),
        }
        return todas_as_probabilidades
        
    except AnaliseTime.DoesNotExist:
        return {} 