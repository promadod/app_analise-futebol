import json
import calendar
import re
import requests
import pandas as pd
import unicodedata
import nest_asyncio
from decimal import Decimal
from datetime import date, datetime, timedelta
from unidecode import unidecode

from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.db import models, transaction
from django.db.models import Sum, Count, Avg, Q, Case, When, DecimalField, F, Value, IntegerField, BooleanField
from django.db.models.functions import TruncMonth, Coalesce
from django.utils.safestring import mark_safe
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.serializers.json import DjangoJSONEncoder
from django.urls import reverse

from .models import (
    Jogo, AnaliseTime, Liga, Time, Aposta, Configuracao, Banca, 
    AnalisePreJogo, Destaque, Mercado, StatSet
)
from .forms import LigaForm, TimeForm, JogoForm, ApostaForm, BancaForm, MercadoForm
from .utils import calcular_probabilidades_jogo
from .scraper_espn import buscar_jogos_espn, raspar_estatisticas_jogo

nest_asyncio.apply()

# -------------------------------------------------------------------------
#                                 UTILS & HELPERS
# -------------------------------------------------------------------------

def remover_acentos(texto):
    nfkd_form = unicodedata.normalize('NFKD', texto)
    return "".join([c for c in nfkd_form if not unicodedata.combining(c)])

def normalize_name(name):
    if not name:
        return ""
    name = unidecode(name).lower()
    name = re.sub(r'[^a-z0-9]', '', name)
    return name

def recalcular_analise_completa():
    print("Recalculo da análise concluído.")

class MockBanca:
    def __init__(self, id, nome):
        self.id = id
        self.nome = nome

class MockMercado:
    def __init__(self, id, nome):
        self.id = id
        self.nome = nome

def calcular_medias_sofridas(time_obj, local):
    medias = {}
    jogos = Jogo.objects.filter(time_casa=time_obj.time) if local == 'casa' else Jogo.objects.filter(time_fora=time_obj.time)
    jogos_count = time_obj.jogos_casa if local == 'casa' else time_obj.jogos_fora
    campos_map = {
        'gols': {'casa': 'placar_fora', 'fora': 'placar_casa'},
        'finalizacoes': {'casa': 'finalizacao_fora', 'fora': 'finalizacao_casa'},
        'chutes': {'casa': 'chutes_no_gol_fora', 'fora': 'chutes_no_gol_casa'},
        'escanteios': {'casa': 'escanteios_fora', 'fora': 'escanteios_casa'},
        'cartoes': {'casa': 'cartoes_amarelos_fora', 'fora': 'cartoes_amarelos_casa'}
    }
    for stat_name, field_map in campos_map.items():
        base_field = field_map[local]
        total_1t = jogos.aggregate(soma=Sum(f'{base_field}_1t'))['soma'] or 0
        total_2t = jogos.aggregate(soma=Sum(f'{base_field}_2t'))['soma'] or 0
        medias[f'{stat_name}_1t'] = total_1t / jogos_count if jogos_count > 0 else 0
        medias[f'{stat_name}_2t'] = total_2t / jogos_count if jogos_count > 0 else 0
        medias[f'{stat_name}_total'] = medias[f'{stat_name}_1t'] + medias[f'{stat_name}_2t']
    return medias

def calcular_metricas_btts(time, local):
    if local == 'casa':
        jogos = Jogo.objects.filter(time_casa=time)
        campo_gols_feitos = 'placar_casa_total'
        campo_gols_sofridos = 'placar_fora_total'
    else: 
        jogos = Jogo.objects.filter(time_fora=time)
        campo_gols_feitos = 'placar_fora_total'
        campo_gols_sofridos = 'placar_casa_total'
    total_jogos = jogos.count()
    if total_jogos == 0:
        return {'pct_marcando': 0, 'pct_sofrendo': 0, 'total_jogos': 0}
    jogos_marcando = jogos.filter(**{f'{campo_gols_feitos}__gt': 0}).count()
    jogos_sofrendo = jogos.filter(**{f'{campo_gols_sofridos}__gt': 0}).count()
    return {
        'pct_marcando': (jogos_marcando / total_jogos) * 100,
        'pct_sofrendo': (jogos_sofrendo / total_jogos) * 100,
        'total_jogos': total_jogos
    }

def calcular_metricas_over15(time):
    jogos_casa = Jogo.objects.filter(time_casa=time)
    jogos_fora = Jogo.objects.filter(time_fora=time)
    total_casa = jogos_casa.count()
    total_fora = jogos_fora.count()
    over15_casa = 0
    if total_casa > 0:
        over15_casa = jogos_casa.annotate(total_gols=Sum('placar_casa_total') + Sum('placar_fora_total')).filter(total_gols__gt=1.5).count()
        pct_over15_casa = (over15_casa / total_casa) * 100
    else:
        pct_over15_casa = 0
    over15_fora = 0
    if total_fora > 0:
        over15_fora = jogos_fora.annotate(total_gols=Sum('placar_casa_total') + Sum('placar_fora_total')).filter(total_gols__gt=1.5).count()
        pct_over15_fora = (over15_fora / total_fora) * 100
    else:
        pct_over15_fora = 0
    return {
        'pct_over15_casa': pct_over15_casa, 'total_jogos_casa': total_casa,
        'pct_over15_fora': pct_over15_fora, 'total_jogos_fora': total_fora,
    }

def _get_individual_team_stats(time: Time, location: str):
    if location == 'casa':
        stats_db = Jogo.objects.filter(time_casa=time).aggregate(
            total=Count('id'),
            gols_1t_o05=Count(Case(When(chutes_no_gol_casa_1t__gt=0, then=1))),
            gols_1t_o15=Count(Case(When(chutes_no_gol_casa_1t__gt=1, then=1))),
            gols_1t_o25=Count(Case(When(chutes_no_gol_casa_1t__gt=2, then=1))),
            gols_2t_o05=Count(Case(When(chutes_no_gol_casa_2t__gt=0, then=1))),
            gols_2t_o15=Count(Case(When(chutes_no_gol_casa_2t__gt=1, then=1))),
            gols_2t_o25=Count(Case(When(chutes_no_gol_casa_2t__gt=2, then=1))),
            fin_1t_o35=Count(Case(When(finalizacao_casa_1t__gt=3, then=1))),
            fin_1t_o45=Count(Case(When(finalizacao_casa_1t__gt=4, then=1))),
            fin_1t_o55=Count(Case(When(finalizacao_casa_1t__gt=5, then=1))),
            fin_2t_o35=Count(Case(When(finalizacao_casa_2t__gt=3, then=1))),
            fin_2t_o45=Count(Case(When(finalizacao_casa_2t__gt=4, then=1))),
            fin_2t_o55=Count(Case(When(finalizacao_casa_2t__gt=5, then=1))),
            esc_1t_o05=Count(Case(When(escanteios_casa_1t__gt=0, then=1))),
            esc_1t_o15=Count(Case(When(escanteios_casa_1t__gt=1, then=1))),
            esc_1t_o25=Count(Case(When(escanteios_casa_1t__gt=2, then=1))),
            esc_2t_o05=Count(Case(When(escanteios_casa_2t__gt=0, then=1))),
            esc_2t_o15=Count(Case(When(escanteios_casa_2t__gt=1, then=1))),
            esc_2t_o25=Count(Case(When(escanteios_casa_2t__gt=2, then=1))),
            car_1t_o05=Count(Case(When(cartoes_amarelos_casa_1t__gt=0, then=1))),
            car_1t_o15=Count(Case(When(cartoes_amarelos_casa_1t__gt=1, then=1))),
            car_1t_o25=Count(Case(When(cartoes_amarelos_casa_1t__gt=2, then=1))),
            car_2t_o05=Count(Case(When(cartoes_amarelos_casa_2t__gt=0, then=1))),
            car_2t_o15=Count(Case(When(cartoes_amarelos_casa_2t__gt=1, then=1))),
            car_2t_o25=Count(Case(When(cartoes_amarelos_casa_2t__gt=2, then=1))),
        )
    else: 
        stats_db = Jogo.objects.filter(time_fora=time).aggregate(
            total=Count('id'),
            gols_1t_o05=Count(Case(When(chutes_no_gol_fora_1t__gt=0, then=1))),
            gols_1t_o15=Count(Case(When(chutes_no_gol_fora_1t__gt=1, then=1))),
            gols_1t_o25=Count(Case(When(chutes_no_gol_fora_1t__gt=2, then=1))),
            gols_2t_o05=Count(Case(When(chutes_no_gol_fora_2t__gt=0, then=1))),
            gols_2t_o15=Count(Case(When(chutes_no_gol_fora_2t__gt=1, then=1))),
            gols_2t_o25=Count(Case(When(chutes_no_gol_fora_2t__gt=2, then=1))),
            fin_1t_o35=Count(Case(When(finalizacao_fora_1t__gt=3, then=1))),
            fin_1t_o45=Count(Case(When(finalizacao_fora_1t__gt=4, then=1))),
            fin_1t_o55=Count(Case(When(finalizacao_fora_1t__gt=5, then=1))),
            fin_2t_o35=Count(Case(When(finalizacao_fora_2t__gt=3, then=1))),
            fin_2t_o45=Count(Case(When(finalizacao_fora_2t__gt=4, then=1))),
            fin_2t_o55=Count(Case(When(finalizacao_fora_2t__gt=5, then=1))),
            esc_1t_o05=Count(Case(When(escanteios_fora_1t__gt=0, then=1))),
            esc_1t_o15=Count(Case(When(escanteios_fora_1t__gt=1, then=1))),
            esc_1t_o25=Count(Case(When(escanteios_fora_1t__gt=2, then=1))),
            esc_2t_o05=Count(Case(When(escanteios_fora_2t__gt=0, then=1))),
            esc_2t_o15=Count(Case(When(escanteios_fora_2t__gt=1, then=1))),
            esc_2t_o25=Count(Case(When(escanteios_fora_2t__gt=2, then=1))),
            car_1t_o05=Count(Case(When(cartoes_amarelos_fora_1t__gt=0, then=1))),
            car_1t_o15=Count(Case(When(cartoes_amarelos_fora_1t__gt=1, then=1))),
            car_1t_o25=Count(Case(When(cartoes_amarelos_fora_1t__gt=2, then=1))),
            car_2t_o05=Count(Case(When(cartoes_amarelos_fora_2t__gt=0, then=1))),
            car_2t_o15=Count(Case(When(cartoes_amarelos_fora_2t__gt=1, then=1))),
            car_2t_o25=Count(Case(When(cartoes_amarelos_fora_2t__gt=2, then=1))),
        )
    
    total_jogos = stats_db['total']
    
    def calc_prob(key):
        if total_jogos == 0:
            return Decimal('0.0')
        total_eventos = stats_db.get(key, 0) or 0
        return (Decimal(total_eventos) / Decimal(total_jogos)) * 100

    stats = {
        'total_jogos': total_jogos,
        'stats_1t': {
            'chutes_no_gol': {
                'o05': calc_prob('gols_1t_o05'), 'o15': calc_prob('gols_1t_o15'), 'o25': calc_prob('gols_1t_o25'),
            }, 'finalizacoes': {
                'o35': calc_prob('fin_1t_o35'), 'o45': calc_prob('fin_1t_o45'), 'o55': calc_prob('fin_1t_o55'),
            }, 'escanteios': {
                'o05': calc_prob('esc_1t_o05'), 'o15': calc_prob('esc_1t_o15'), 'o25': calc_prob('esc_1t_o25'),
            }, 'cartoes': {
                'o05': calc_prob('car_1t_o05'), 'o15': calc_prob('car_1t_o15'), 'o25': calc_prob('car_1t_o25'),
            },
        },
        'stats_2t': {
             'chutes_no_gol': {
                'o05': calc_prob('gols_2t_o05'), 'o15': calc_prob('gols_2t_o15'), 'o25': calc_prob('gols_2t_o25'),
            }, 'finalizacoes': {
                'o35': calc_prob('fin_2t_o35'), 'o45': calc_prob('fin_2t_o45'), 'o55': calc_prob('fin_2t_o55'),
            }, 'escanteios': {
                'o05': calc_prob('esc_2t_o05'), 'o15': calc_prob('esc_2t_o15'), 'o25': calc_prob('esc_2t_o25'),
            }, 'cartoes': {
                'o05': calc_prob('car_2t_o05'), 'o15': calc_prob('car_2t_o15'), 'o25': calc_prob('car_2t_o25'),
            },
        }
    }
    return stats

def _get_team_stats_bundle(time: Time):
    casa_stats = Jogo.objects.filter(time_casa=time).aggregate(
        total=Count('id'),
        gols_1t_o05=Count(Case(When(chutes_no_gol_casa_1t__gt=0, then=1))),
        gols_1t_o15=Count(Case(When(chutes_no_gol_casa_1t__gt=1, then=1))),
        gols_1t_o25=Count(Case(When(chutes_no_gol_casa_1t__gt=2, then=1))),
        gols_2t_o05=Count(Case(When(chutes_no_gol_casa_2t__gt=0, then=1))),
        gols_2t_o15=Count(Case(When(chutes_no_gol_casa_2t__gt=1, then=1))),
        gols_2t_o25=Count(Case(When(chutes_no_gol_casa_2t__gt=2, then=1))),
        fin_1t_o35=Count(Case(When(finalizacao_casa_1t__gt=3, then=1))),
        fin_1t_o45=Count(Case(When(finalizacao_casa_1t__gt=4, then=1))),
        fin_1t_o55=Count(Case(When(finalizacao_casa_1t__gt=5, then=1))),
        fin_2t_o35=Count(Case(When(finalizacao_casa_2t__gt=3, then=1))),
        fin_2t_o45=Count(Case(When(finalizacao_casa_2t__gt=4, then=1))),
        fin_2t_o55=Count(Case(When(finalizacao_casa_2t__gt=5, then=1))),
        esc_1t_o05=Count(Case(When(escanteios_casa_1t__gt=0, then=1))),
        esc_1t_o15=Count(Case(When(escanteios_casa_1t__gt=1, then=1))),
        esc_1t_o25=Count(Case(When(escanteios_casa_1t__gt=2, then=1))),
        esc_2t_o05=Count(Case(When(escanteios_casa_2t__gt=0, then=1))),
        esc_2t_o15=Count(Case(When(escanteios_casa_2t__gt=1, then=1))),
        esc_2t_o25=Count(Case(When(escanteios_casa_2t__gt=2, then=1))),
        car_1t_o05=Count(Case(When(cartoes_amarelos_casa_1t__gt=0, then=1))),
        car_1t_o15=Count(Case(When(cartoes_amarelos_casa_1t__gt=1, then=1))),
        car_1t_o25=Count(Case(When(cartoes_amarelos_casa_1t__gt=2, then=1))),
        car_2t_o05=Count(Case(When(cartoes_amarelos_casa_2t__gt=0, then=1))),
        car_2t_o15=Count(Case(When(cartoes_amarelos_casa_2t__gt=1, then=1))),
        car_2t_o25=Count(Case(When(cartoes_amarelos_casa_2t__gt=2, then=1))),
    )

    fora_stats = Jogo.objects.filter(time_fora=time).aggregate(
        total=Count('id'),
        gols_1t_o05=Count(Case(When(chutes_no_gol_fora_1t__gt=0, then=1))),
        gols_1t_o15=Count(Case(When(chutes_no_gol_fora_1t__gt=1, then=1))),
        gols_1t_o25=Count(Case(When(chutes_no_gol_fora_1t__gt=2, then=1))),
        gols_2t_o05=Count(Case(When(chutes_no_gol_fora_2t__gt=0, then=1))),
        gols_2t_o15=Count(Case(When(chutes_no_gol_fora_2t__gt=1, then=1))),
        gols_2t_o25=Count(Case(When(chutes_no_gol_fora_2t__gt=2, then=1))),
        fin_1t_o35=Count(Case(When(finalizacao_fora_1t__gt=3, then=1))),
        fin_1t_o45=Count(Case(When(finalizacao_fora_1t__gt=4, then=1))),
        fin_1t_o55=Count(Case(When(finalizacao_fora_1t__gt=5, then=1))),
        fin_2t_o35=Count(Case(When(finalizacao_fora_2t__gt=3, then=1))),
        fin_2t_o45=Count(Case(When(finalizacao_fora_2t__gt=4, then=1))),
        fin_2t_o55=Count(Case(When(finalizacao_fora_2t__gt=5, then=1))),
        esc_1t_o05=Count(Case(When(escanteios_fora_1t__gt=0, then=1))),
        esc_1t_o15=Count(Case(When(escanteios_fora_1t__gt=1, then=1))),
        esc_1t_o25=Count(Case(When(escanteios_fora_1t__gt=2, then=1))),
        esc_2t_o05=Count(Case(When(escanteios_fora_2t__gt=0, then=1))),
        esc_2t_o15=Count(Case(When(escanteios_fora_2t__gt=1, then=1))),
        esc_2t_o25=Count(Case(When(escanteios_fora_2t__gt=2, then=1))),
        car_1t_o05=Count(Case(When(cartoes_amarelos_fora_1t__gt=0, then=1))),
        car_1t_o15=Count(Case(When(cartoes_amarelos_fora_1t__gt=1, then=1))),
        car_1t_o25=Count(Case(When(cartoes_amarelos_fora_1t__gt=2, then=1))),
        car_2t_o05=Count(Case(When(cartoes_amarelos_fora_2t__gt=0, then=1))),
        car_2t_o15=Count(Case(When(cartoes_amarelos_fora_2t__gt=1, then=1))),
        car_2t_o25=Count(Case(When(cartoes_amarelos_fora_2t__gt=2, then=1))),
    )

    total_jogos = casa_stats['total'] + fora_stats['total']
    
    def calc_prob(key_casa, key_fora):
        if total_jogos == 0:
            return Decimal('0.0')
        total_eventos = (casa_stats.get(key_casa, 0) or 0) + (fora_stats.get(key_fora, 0) or 0)
        return (Decimal(total_eventos) / Decimal(total_jogos)) * 100

    stats = {
        'total_jogos': total_jogos,
        'stats_1t': {
            'chutes_no_gol': {
                'o05': calc_prob('gols_1t_o05', 'gols_1t_o05'),
                'o15': calc_prob('gols_1t_o15', 'gols_1t_o15'),
                'o25': calc_prob('gols_1t_o25', 'gols_1t_o25'),
            },
            'finalizacoes': {
                'o35': calc_prob('fin_1t_o35', 'fin_1t_o35'),
                'o45': calc_prob('fin_1t_o45', 'fin_1t_o45'),
                'o55': calc_prob('fin_1t_o55', 'fin_1t_o55'),
            },
            'escanteios': {
                'o05': calc_prob('esc_1t_o05', 'esc_1t_o05'),
                'o15': calc_prob('esc_1t_o15', 'esc_1t_o15'),
                'o25': calc_prob('esc_1t_o25', 'esc_1t_o25'),
            },
            'cartoes': {
                'o05': calc_prob('car_1t_o05', 'car_1t_o05'),
                'o15': calc_prob('car_1t_o15', 'car_1t_o15'),
                'o25': calc_prob('car_1t_o25', 'car_1t_o25'),
            },
        },
        'stats_2t': {
             'chutes_no_gol': {
                'o05': calc_prob('gols_2t_o05', 'gols_2t_o05'),
                'o15': calc_prob('gols_2t_o15', 'gols_2t_o15'),
                'o25': calc_prob('gols_2t_o25', 'gols_2t_o25'),
            },
            'finalizacoes': {
                'o35': calc_prob('fin_2t_o35', 'fin_2t_o35'),
                'o45': calc_prob('fin_2t_o45', 'fin_2t_o45'),
                'o55': calc_prob('fin_2t_o55', 'fin_2t_o55'),
            },
            'escanteios': {
                'o05': calc_prob('esc_2t_o05', 'esc_2t_o05'),
                'o15': calc_prob('esc_2t_o15', 'esc_2t_o15'),
                'o25': calc_prob('esc_2t_o25', 'esc_2t_o25'),
            },
            'cartoes': {
                'o05': calc_prob('car_2t_o05', 'car_2t_o05'),
                'o15': calc_prob('car_2t_o15', 'car_2t_o15'),
                'o25': calc_prob('car_2t_o25', 'car_2t_o25'),
            },
        }
    }
    return stats

def atualizar_estatisticas_do_jogo(jogo):
    time_casa = jogo.time_casa
    time_fora = jogo.time_fora
    stats_casa, created_casa = AnaliseTime.objects.get_or_create(time=time_casa, defaults={'liga': time_casa.liga})
    stats_fora, created_fora = AnaliseTime.objects.get_or_create(time=time_fora, defaults={'liga': time_fora.liga})

    jogos_casa_antigos = stats_casa.jogos_casa
    stats_casa.media_placar_casa_1t = ((stats_casa.media_placar_casa_1t * jogos_casa_antigos) + jogo.placar_casa_1t) / (jogos_casa_antigos + 1)
    stats_casa.media_placar_casa_2t = ((stats_casa.media_placar_casa_2t * jogos_casa_antigos) + jogo.placar_casa_2t) / (jogos_casa_antigos + 1)
    stats_casa.media_placar_casa_total = ((stats_casa.media_placar_casa_total * jogos_casa_antigos) + jogo.placar_casa_total) / (jogos_casa_antigos + 1)
    stats_casa.media_finalizacao_casa_1t = ((stats_casa.media_finalizacao_casa_1t * jogos_casa_antigos) + jogo.finalizacao_casa_1t) / (jogos_casa_antigos + 1)
    stats_casa.media_finalizacao_casa_2t = ((stats_casa.media_finalizacao_casa_2t * jogos_casa_antigos) + jogo.finalizacao_casa_2t) / (jogos_casa_antigos + 1)
    stats_casa.media_finalizacao_casa_total = ((stats_casa.media_finalizacao_casa_total * jogos_casa_antigos) + jogo.finalizacao_casa_total) / (jogos_casa_antigos + 1)
    stats_casa.media_chutes_no_gol_casa_1t = ((stats_casa.media_chutes_no_gol_casa_1t * jogos_casa_antigos) + jogo.chutes_no_gol_casa_1t) / (jogos_casa_antigos + 1)
    stats_casa.media_chutes_no_gol_casa_2t = ((stats_casa.media_chutes_no_gol_casa_2t * jogos_casa_antigos) + jogo.chutes_no_gol_casa_2t) / (jogos_casa_antigos + 1)
    stats_casa.media_chutes_no_gol_casa_total = ((stats_casa.media_chutes_no_gol_casa_total * jogos_casa_antigos) + jogo.chutes_no_gol_casa_total) / (jogos_casa_antigos + 1)
    stats_casa.media_escanteios_casa_1t = ((stats_casa.media_escanteios_casa_1t * jogos_casa_antigos) + jogo.escanteios_casa_1t) / (jogos_casa_antigos + 1)
    stats_casa.media_escanteios_casa_2t = ((stats_casa.media_escanteios_casa_2t * jogos_casa_antigos) + jogo.escanteios_casa_2t) / (jogos_casa_antigos + 1)
    stats_casa.media_escanteios_casa_total = ((stats_casa.media_escanteios_casa_total * jogos_casa_antigos) + jogo.escanteios_casa_total) / (jogos_casa_antigos + 1)
    stats_casa.media_cartoes_amarelos_casa_1t = ((stats_casa.media_cartoes_amarelos_casa_1t * jogos_casa_antigos) + jogo.cartoes_amarelos_casa_1t) / (jogos_casa_antigos + 1)
    stats_casa.media_cartoes_amarelos_casa_2t = ((stats_casa.media_cartoes_amarelos_casa_2t * jogos_casa_antigos) + jogo.cartoes_amarelos_casa_2t) / (jogos_casa_antigos + 1)
    stats_casa.media_cartoes_amarelos_casa_total = ((stats_casa.media_cartoes_amarelos_casa_total * jogos_casa_antigos) + jogo.cartoes_amarelos_casa_total) / (jogos_casa_antigos + 1)
    stats_casa.jogos_casa += 1

    jogos_fora_antigos = stats_fora.jogos_fora
    stats_fora.media_placar_fora_1t = ((stats_fora.media_placar_fora_1t * jogos_fora_antigos) + jogo.placar_fora_1t) / (jogos_fora_antigos + 1)
    stats_fora.media_placar_fora_2t = ((stats_fora.media_placar_fora_2t * jogos_fora_antigos) + jogo.placar_fora_2t) / (jogos_fora_antigos + 1)
    stats_fora.media_placar_fora_total = ((stats_fora.media_placar_fora_total * jogos_fora_antigos) + jogo.placar_fora_total) / (jogos_fora_antigos + 1)
    stats_fora.media_finalizacao_fora_1t = ((stats_fora.media_finalizacao_fora_1t * jogos_fora_antigos) + jogo.finalizacao_fora_1t) / (jogos_fora_antigos + 1)
    stats_fora.media_finalizacao_fora_2t = ((stats_fora.media_finalizacao_fora_2t * jogos_fora_antigos) + jogo.finalizacao_fora_2t) / (jogos_fora_antigos + 1)
    stats_fora.media_finalizacao_fora_total = ((stats_fora.media_finalizacao_fora_total * jogos_fora_antigos) + jogo.finalizacao_fora_total) / (jogos_fora_antigos + 1)
    stats_fora.media_chutes_no_gol_fora_1t = ((stats_fora.media_chutes_no_gol_fora_1t * jogos_fora_antigos) + jogo.chutes_no_gol_fora_1t) / (jogos_fora_antigos + 1)
    stats_fora.media_chutes_no_gol_fora_2t = ((stats_fora.media_chutes_no_gol_fora_2t * jogos_fora_antigos) + jogo.chutes_no_gol_fora_2t) / (jogos_fora_antigos + 1)
    stats_fora.media_chutes_no_gol_fora_total = ((stats_fora.media_chutes_no_gol_fora_total * jogos_fora_antigos) + jogo.chutes_no_gol_fora_total) / (jogos_fora_antigos + 1)
    stats_fora.media_escanteios_fora_1t = ((stats_fora.media_escanteios_fora_1t * jogos_fora_antigos) + jogo.escanteios_fora_1t) / (jogos_fora_antigos + 1)
    stats_fora.media_escanteios_fora_2t = ((stats_fora.media_escanteios_fora_2t * jogos_fora_antigos) + jogo.escanteios_fora_2t) / (jogos_fora_antigos + 1)
    stats_fora.media_escanteios_fora_total = ((stats_fora.media_escanteios_fora_total * jogos_fora_antigos) + jogo.escanteios_fora_total) / (jogos_fora_antigos + 1)
    stats_fora.media_cartoes_amarelos_fora_1t = ((stats_fora.media_cartoes_amarelos_fora_1t * jogos_fora_antigos) + jogo.cartoes_amarelos_fora_1t) / (jogos_fora_antigos + 1)
    stats_fora.media_cartoes_amarelos_fora_2t = ((stats_fora.media_cartoes_amarelos_fora_2t * jogos_fora_antigos) + jogo.cartoes_amarelos_fora_2t) / (jogos_fora_antigos + 1)
    stats_fora.media_cartoes_amarelos_fora_total = ((stats_fora.media_cartoes_amarelos_fora_total * jogos_fora_antigos) + jogo.cartoes_amarelos_fora_total) / (jogos_fora_antigos + 1)
    stats_fora.jogos_fora += 1
    
    jogos_gerais_antigos_casa = stats_casa.jogos
    jogos_gerais_antigos_fora = stats_fora.jogos
    
    stats_casa.jogos += 1
    stats_fora.jogos += 1

    stats_casa.media_placar_geral_1t = ((stats_casa.media_placar_geral_1t * jogos_gerais_antigos_casa) + jogo.placar_casa_1t) / stats_casa.jogos
    stats_casa.media_placar_geral_2t = ((stats_casa.media_placar_geral_2t * jogos_gerais_antigos_casa) + jogo.placar_casa_2t) / stats_casa.jogos
    stats_casa.media_placar_geral_total = ((stats_casa.media_placar_geral_total * jogos_gerais_antigos_casa) + jogo.placar_casa_total) / stats_casa.jogos
    stats_casa.media_finalizacao_geral_1t = ((stats_casa.media_finalizacao_geral_1t * jogos_gerais_antigos_casa) + jogo.finalizacao_casa_1t) / stats_casa.jogos
    stats_casa.media_finalizacao_geral_2t = ((stats_casa.media_finalizacao_geral_2t * jogos_gerais_antigos_casa) + jogo.finalizacao_casa_2t) / stats_casa.jogos
    stats_casa.media_finalizacao_geral_total = ((stats_casa.media_finalizacao_geral_total * jogos_gerais_antigos_casa) + jogo.finalizacao_casa_total) / stats_casa.jogos
    stats_casa.media_chutes_no_gol_geral_1t = ((stats_casa.media_chutes_no_gol_geral_1t * jogos_gerais_antigos_casa) + jogo.chutes_no_gol_casa_1t) / stats_casa.jogos
    stats_casa.media_chutes_no_gol_geral_2t = ((stats_casa.media_chutes_no_gol_geral_2t * jogos_gerais_antigos_casa) + jogo.chutes_no_gol_casa_2t) / stats_casa.jogos
    stats_casa.media_chutes_no_gol_geral_total = ((stats_casa.media_chutes_no_gol_geral_total * jogos_gerais_antigos_casa) + jogo.chutes_no_gol_casa_total) / stats_casa.jogos
    stats_casa.media_escanteios_geral_1t = ((stats_casa.media_escanteios_geral_1t * jogos_gerais_antigos_casa) + jogo.escanteios_casa_1t) / stats_casa.jogos
    stats_casa.media_escanteios_geral_2t = ((stats_casa.media_escanteios_geral_2t * jogos_gerais_antigos_casa) + jogo.escanteios_casa_2t) / stats_casa.jogos
    stats_casa.media_escanteios_geral_total = ((stats_casa.media_escanteios_geral_total * jogos_gerais_antigos_casa) + jogo.escanteios_casa_total) / stats_casa.jogos
    stats_casa.media_cartoes_amarelos_geral_1t = ((stats_casa.media_cartoes_amarelos_geral_1t * jogos_gerais_antigos_casa) + jogo.cartoes_amarelos_casa_1t) / stats_casa.jogos
    stats_casa.media_cartoes_amarelos_geral_2t = ((stats_casa.media_cartoes_amarelos_geral_2t * jogos_gerais_antigos_casa) + jogo.cartoes_amarelos_casa_2t) / stats_casa.jogos
    stats_casa.media_cartoes_amarelos_geral_total = ((stats_casa.media_cartoes_amarelos_geral_total * jogos_gerais_antigos_casa) + jogo.cartoes_amarelos_casa_total) / stats_casa.jogos

    stats_fora.media_placar_geral_1t = ((stats_fora.media_placar_geral_1t * jogos_gerais_antigos_fora) + jogo.placar_fora_1t) / stats_fora.jogos
    stats_fora.media_placar_geral_2t = ((stats_fora.media_placar_geral_2t * jogos_gerais_antigos_fora) + jogo.placar_fora_2t) / stats_fora.jogos
    stats_fora.media_placar_geral_total = ((stats_fora.media_placar_geral_total * jogos_gerais_antigos_fora) + jogo.placar_fora_total) / stats_fora.jogos
    stats_fora.media_finalizacao_geral_1t = ((stats_fora.media_finalizacao_geral_1t * jogos_gerais_antigos_fora) + jogo.finalizacao_fora_1t) / stats_fora.jogos
    stats_fora.media_finalizacao_geral_2t = ((stats_fora.media_finalizacao_geral_2t * jogos_gerais_antigos_fora) + jogo.finalizacao_fora_2t) / stats_fora.jogos
    stats_fora.media_finalizacao_geral_total = ((stats_fora.media_finalizacao_geral_total * jogos_gerais_antigos_fora) + jogo.finalizacao_fora_total) / stats_fora.jogos
    stats_fora.media_chutes_no_gol_geral_1t = ((stats_fora.media_chutes_no_gol_geral_1t * jogos_gerais_antigos_fora) + jogo.chutes_no_gol_fora_1t) / stats_fora.jogos
    stats_fora.media_chutes_no_gol_geral_2t = ((stats_fora.media_chutes_no_gol_geral_2t * jogos_gerais_antigos_fora) + jogo.chutes_no_gol_fora_2t) / stats_fora.jogos
    stats_fora.media_chutes_no_gol_geral_total = ((stats_fora.media_chutes_no_gol_geral_total * jogos_gerais_antigos_fora) + jogo.chutes_no_gol_fora_total) / stats_fora.jogos
    stats_fora.media_escanteios_geral_1t = ((stats_fora.media_escanteios_geral_1t * jogos_gerais_antigos_fora) + jogo.escanteios_fora_1t) / stats_fora.jogos
    stats_fora.media_escanteios_geral_2t = ((stats_fora.media_escanteios_geral_2t * jogos_gerais_antigos_fora) + jogo.escanteios_fora_2t) / stats_fora.jogos
    stats_fora.media_escanteios_geral_total = ((stats_fora.media_escanteios_geral_total * jogos_gerais_antigos_fora) + jogo.escanteios_fora_total) / stats_fora.jogos
    stats_fora.media_cartoes_amarelos_geral_1t = ((stats_fora.media_cartoes_amarelos_geral_1t * jogos_gerais_antigos_fora) + jogo.cartoes_amarelos_fora_1t) / stats_fora.jogos
    stats_fora.media_cartoes_amarelos_geral_2t = ((stats_fora.media_cartoes_amarelos_geral_2t * jogos_gerais_antigos_fora) + jogo.cartoes_amarelos_fora_2t) / stats_fora.jogos
    stats_fora.media_cartoes_amarelos_geral_total = ((stats_fora.media_cartoes_amarelos_geral_total * jogos_gerais_antigos_fora) + jogo.cartoes_amarelos_fora_total) / stats_fora.jogos
    
    stats_casa.save()
    stats_fora.save()
    print(f"Estatísticas atualizadas para {time_casa.nome} e {time_fora.nome}")

# -------------------------------------------------------------------------
#                                 DASHBOARD & HOME
# -------------------------------------------------------------------------

@login_required
def home(request, banca_id=None, year=None, month=None): 
    today = date.today()
    if year is None or month is None:
        year, month = today.year, today.month
    current_date = date(int(year), int(month), 1)

    prev_month_date = current_date - timedelta(days=1)
    next_month_date = (current_date.replace(day=28) + timedelta(days=4)).replace(day=1)
    is_future = next_month_date > today.replace(day=1)

    banca_selecionada = None 
    if banca_id:
        banca_selecionada = get_object_or_404(Banca, id=banca_id)
    else:
        try:
            banca_selecionada = Banca.objects.get(id=4)
        except Banca.DoesNotExist:
            banca_selecionada = Banca.objects.filter(ativa=True).first()

    todas_as_bancas = Banca.objects.all().order_by('nome')
    todas_as_ligas = Liga.objects.all().order_by('nome')
    todos_os_times = Time.objects.all().order_by('nome')
    
    contexto = {
        'year': year,
        'month': month, 
        'month_name': calendar.month_name[int(month)].upper(),
        'banca_selecionada': banca_selecionada, 
        'todas_as_bancas': todas_as_bancas, 
        'kpis': None, 'top_mercados': None, 'month_days': [], 'daily_results': {},
        'prev_year': prev_month_date.year, 'prev_month': prev_month_date.month,
        'next_year': next_month_date.year, 'next_month': next_month_date.month,
        'is_future': is_future,
        'todas_as_ligas': todas_as_ligas,
        'todos_os_times': todos_os_times,
        'liga_selecionada_id': None,
        'time_casa_selecionado_id': None,
        'time_fora_selecionado_id': None,
        'time_casa_selecionado': None,
        'time_fora_selecionado': None,
        'ultimos_jogos_casa': [],
        'ultimos_jogos_fora': [],
    }

    if banca_selecionada:
        apostas_do_mes = Aposta.objects.filter(
            banca=banca_selecionada, data__year=year, data__month=month
        ).exclude(resultado='PENDING')
        
        resultados_diarios_qs = apostas_do_mes.values('data__day').annotate(total_retorno=Sum('retorno'))
        daily_results = {}
        for resultado_dia in resultados_diarios_qs:
            dia = resultado_dia['data__day']
            total_retorno = resultado_dia['total_retorno']
            if total_retorno is not None and banca_selecionada.valor_inicial > 0:
                percentual = (total_retorno / banca_selecionada.valor_inicial) * 100
                daily_results[dia] = round(percentual, 2)
        contexto['daily_results'] = daily_results

        cal = calendar.Calendar()
        month_days = cal.monthdayscalendar(int(year), int(month))
        contexto['month_days'] = month_days

        if apostas_do_mes.exists():
            kpis_agg = apostas_do_mes.aggregate(
                lucro_total=Coalesce(Sum('retorno'), Decimal('0.0')),
                total_apostado=Coalesce(Sum('valor_apostado'), Decimal('0.0')),
                odd_media=Coalesce(Avg('odd'), Decimal('0.0')),
                total_apostas=Count('id'),
                greens=Count('id', filter=Q(resultado='GREEN'))
            )
            if banca_selecionada.valor_inicial > 0:
                kpis_agg['crescimento_banca'] = (kpis_agg['lucro_total'] / banca_selecionada.valor_inicial) * 100
            else: kpis_agg['crescimento_banca'] = 0
            kpis_agg['roi'] = (kpis_agg['lucro_total'] / kpis_agg['total_apostado']) * 100 if kpis_agg['total_apostado'] > 0 else 0
            kpis_agg['taxa_acerto'] = (kpis_agg['greens'] / kpis_agg['total_apostas']) * 100 if kpis_agg['total_apostas'] > 0 else 0
            contexto['kpis'] = kpis_agg
        
        top_mercados = Aposta.objects.filter(banca=banca_selecionada, resultado='GREEN').values('mercado').annotate(
            lucro=Sum('retorno')
        ).order_by('-lucro').filter(lucro__gt=0)[:3]
        contexto['top_mercados'] = top_mercados

    liga_id_filtro = request.GET.get('liga')
    time_casa_id_filtro = request.GET.get('time_casa')
    time_fora_id_filtro = request.GET.get('time_fora')

    if time_casa_id_filtro and time_fora_id_filtro:
        try:
            time_casa_selecionado = Time.objects.get(id=time_casa_id_filtro)
            time_fora_selecionado = Time.objects.get(id=time_fora_id_filtro)
            
            ultimos_jogos_casa = Jogo.objects.filter(time_casa=time_casa_selecionado).order_by('-data')[:5]
            ultimos_jogos_fora = Jogo.objects.filter(time_fora=time_fora_selecionado).order_by('-data')[:5]

            contexto['ultimos_jogos_casa'] = ultimos_jogos_casa
            contexto['ultimos_jogos_fora'] = ultimos_jogos_fora
            contexto['time_casa_selecionado'] = time_casa_selecionado
            contexto['time_fora_selecionado'] = time_fora_selecionado
            
            contexto['liga_selecionada_id'] = int(liga_id_filtro) if liga_id_filtro else None
            contexto['time_casa_selecionado_id'] = int(time_casa_id_filtro)
            contexto['time_fora_selecionado_id'] = int(time_fora_id_filtro)
        
        except Time.DoesNotExist:
            contexto['erro'] = 'Um dos times selecionados para a análise de últimos jogos não foi encontrado.'
    
    return render(request, 'app_analise/home.html', contexto)

@login_required
def dashboard_teste_view(request):
    todas_as_bancas = Banca.objects.all()
    todos_os_mercados = Mercado.objects.all()
    
    selected_banca_ids = request.GET.getlist('bancas')
    selected_mercado_ids = request.GET.getlist('mercados')
    periodo_rapido = request.GET.get('periodo', 'geral')
    data_inicio = request.GET.get('data_inicio')
    data_fim = request.GET.get('data_fim')

    if not selected_banca_ids:
        selected_banca_ids_int = list(todas_as_bancas.values_list('id', flat=True))
    else:
        selected_banca_ids_int = [int(id) for id in selected_banca_ids if id.isdigit()]

    apostas = Aposta.objects.all()
    apostas = apostas.filter(banca__id__in=selected_banca_ids_int)

    if selected_mercado_ids:
        selected_mercado_ids_int = [int(id) for id in selected_mercado_ids if id.isdigit()]
        nomes_mercados = list(todos_os_mercados.filter(id__in=selected_mercado_ids_int).values_list('nome', flat=True))
        apostas = apostas.filter(mercado__in=nomes_mercados)

    today = timezone.now().date()
    if data_inicio and data_fim:
        apostas = apostas.filter(data__date__gte=data_inicio, data__date__lte=data_fim)
    elif periodo_rapido == 'hoje':
        apostas = apostas.filter(data__date=today)
    elif periodo_rapido == 'este_mes':
        apostas = apostas.filter(data__year=today.year, data__month=today.month)
    elif periodo_rapido == 'este_ano':
        apostas = apostas.filter(data__year=today.year)
    elif periodo_rapido == 'mes_passado': 
        primeiro_dia_mes_atual = today.replace(day=1)
        ultimo_dia_mes_passado = primeiro_dia_mes_atual - timedelta(days=1)
        primeiro_dia_mes_passado = ultimo_dia_mes_passado.replace(day=1)
        apostas = apostas.filter(data__date__gte=primeiro_dia_mes_passado, data__date__lte=ultimo_dia_mes_passado)
    
    apostas_finalizadas = apostas.exclude(resultado='PENDENTE')
    apostas_pendentes_count = apostas.filter(resultado='PENDENTE').count()

    kpis = apostas_finalizadas.aggregate(
        total_apostado=Coalesce(Sum('valor_apostado'), Decimal('0.0')),
        lucro_prejuizo=Coalesce(Sum('retorno'), Decimal('0.0')),
        total_apostas=Count('id'),
        greens=Count('id', filter=Q(resultado='GREEN')),
        odd_media_greens=Coalesce(Avg('odd', filter=Q(resultado='GREEN')), Decimal('0.0'))
    )
    kpis['taxa_acerto'] = (kpis['greens'] / kpis['total_apostas']) * 100 if kpis['total_apostas'] > 0 else 0
    kpis['roi'] = (kpis['lucro_prejuizo'] / kpis['total_apostado']) * 100 if kpis['total_apostado'] > 0 else 0

    bancas_selecionadas = Banca.objects.filter(id__in=selected_banca_ids_int)
    
    banca_inicial_total = bancas_selecionadas.aggregate(
        total=Coalesce(Sum('valor_inicial'), Decimal('0.0'))
    )['total']
    
    saldo_atual_total = banca_inicial_total + kpis['lucro_prejuizo']
    
    if banca_inicial_total > 0:
        kpis['crescimento_banca'] = (kpis['lucro_prejuizo'] / banca_inicial_total) * 100
    else:
        kpis['crescimento_banca'] = Decimal('0.0')

    evolucao_banca = [] 

    if len(selected_banca_ids_int) == 1:
        try:
            banca_obj = bancas_selecionadas.first() 
            if banca_obj: 
                apostas_banca = apostas_finalizadas.filter(banca=banca_obj).order_by('data')
                
                saldo = banca_obj.valor_inicial
                evolucao_banca.append({'data': 'Início', 'saldo': float(saldo)})
                for aposta in apostas_banca:
                    saldo += aposta.retorno
                    evolucao_banca.append({'data': aposta.data.strftime('%Y-%m-%d %H:%M'), 'saldo': float(saldo)})
        except Exception as e:
            print(f"Erro ao calcular evolução da banca: {e}")
            pass 

    resultados_periodo = apostas_finalizadas.aggregate(
        greens=Count('id', filter=Q(resultado='GREEN')),
        reds=Count('id', filter=Q(resultado='RED')),
        voids=Count('id', filter=Q(resultado='VOID'))
    )

    desempenho_mercado = list(apostas_finalizadas.values('mercado').annotate(
        ganhos=Coalesce(Sum('retorno', filter=Q(retorno__gt=0)), Decimal('0.0')),
        perdas=Coalesce(Sum('retorno', filter=Q(retorno__lt=0)), Decimal('0.0'))
    ).order_by('-ganhos'))
    
    resultado_liquido_mercado = list(apostas_finalizadas.values('mercado').annotate(
        liquido=Sum('retorno')
    ).order_by('-liquido'))

    contexto = {
        'todas_as_bancas': todas_as_bancas,
        'todos_os_mercados': todos_os_mercados,
        'selected_banca_ids': selected_banca_ids_int, 
        'selected_mercado_ids': [int(id) for id in selected_mercado_ids if id.isdigit()],
        'apostas': apostas.order_by('-data'),
        'apostas_pendentes_count': apostas_pendentes_count,
        'kpis': kpis, 
        
        'banca_inicial': banca_inicial_total,
        'saldo_atual': saldo_atual_total,      
        
        'evolucao_banca': json.dumps(evolucao_banca),
        'resultados_periodo': json.dumps([resultados_periodo.get('greens', 0), resultados_periodo.get('reds', 0)]), 
        'desempenho_mercado_data': resultado_liquido_mercado, 
        'mercados_labels_json': json.dumps([d['mercado'] for d in desempenho_mercado]),
        'mercados_ganhos_json': json.dumps([float(d['ganhos']) for d in desempenho_mercado]),
        'mercados_perdidos_json': json.dumps([float(abs(d['perdas'])) for d in desempenho_mercado]),
        'dados_pie_chart_json': json.dumps([resultados_periodo.get('greens', 0), resultados_periodo.get('reds', 0)]),
        'datas_evolucao_json': json.dumps([d['data'] for d in evolucao_banca]),
        'saldo_evolucao_json': json.dumps([d['saldo'] for d in evolucao_banca]),
        
        'filtros_aplicados': {
            'periodo': periodo_rapido,
            'data_inicio': data_inicio,
            'data_fim': data_fim,
        }
    }
    
    return render(request, 'app_analise/dashboard_apostas.html', contexto)

def dashboard_apostas_view(request):
    bancas = Banca.objects.filter(ativa=True)
    banca_selecionada_id = request.GET.get('banca')
    periodo = request.GET.get('periodo', 'geral')
    data_inicio_str = request.GET.get('data_inicio')
    data_fim_str = request.GET.get('data_fim')

    apostas_filtradas_por_data = Aposta.objects.all()
    today = date.today()
    if periodo == 'hoje':
        apostas_filtradas_por_data = apostas_filtradas_por_data.filter(data__date=today)
    elif periodo == 'mes':
        apostas_filtradas_por_data = apostas_filtradas_por_data.filter(data__year=today.year, data__month=today.month)
    elif periodo == 'ano':
        apostas_filtradas_por_data = apostas_filtradas_por_data.filter(data__year=today.year)
    elif periodo == 'datas' and data_inicio_str and data_fim_str:
        apostas_filtradas_por_data = apostas_filtradas_por_data.filter(data__date__range=[data_inicio_str, data_fim_str])

    apostas_kpi = apostas_filtradas_por_data
    banca_selecionada = None
    if banca_selecionada_id:
        apostas_kpi = apostas_kpi.filter(banca_id=banca_selecionada_id)
        banca_selecionada = Banca.objects.filter(id=banca_selecionada_id).first()

    if banca_selecionada:
        banca_inicial = banca_selecionada.valor_inicial
        saldo_total_bancas = Banca.objects.filter(ativa=True).aggregate(total=Sum('valor_inicial'))['total'] or Decimal('0.00')
        saldo_atual_geral = saldo_total_bancas + (Aposta.objects.aggregate(total=Sum('retorno'))['total'] or Decimal('0.00'))
    else:
        banca_inicial = Banca.objects.filter(ativa=True).aggregate(total=Sum('valor_inicial'))['total'] or Decimal('0.00')
        saldo_atual_geral = banca_inicial + (Aposta.objects.aggregate(total=Sum('retorno'))['total'] or Decimal('0.00'))
        
    total_apostado = apostas_kpi.aggregate(total=Sum('valor_apostado'))['total'] or Decimal('0.00')
    lucro_prejuizo_total = apostas_kpi.aggregate(total=Sum('retorno'))['total'] or Decimal('0.00')
    saldo_atual = banca_inicial + lucro_prejuizo_total if banca_selecionada else saldo_atual_geral
    roi = (lucro_prejuizo_total / total_apostado * 100) if total_apostado > 0 else Decimal('0.00')
    total_apostas = apostas_kpi.count()
    greens = apostas_kpi.filter(resultado='GREEN').count()
    reds = apostas_kpi.filter(resultado='RED').count()
    taxa_acerto = (greens / (greens + reds) * 100) if (greens + reds) > 0 else 0
    odd_media = apostas_kpi.filter(resultado='GREEN').aggregate(avg_odd=Avg('odd'))['avg_odd'] or 0
    
    apostas_periodo_evolucao = apostas_kpi.order_by('data')
    datas_evolucao = []
    saldo_evolucao = []

    if apostas_periodo_evolucao:
        primeira_data = apostas_periodo_evolucao.first().data
        retorno_anterior_query = Aposta.objects.filter(data__lt=primeira_data)
        if banca_selecionada:
             retorno_anterior_query = retorno_anterior_query.filter(banca=banca_selecionada)
        
        retorno_anterior = retorno_anterior_query.aggregate(total=Sum('retorno'))['total'] or Decimal('0.00')
        saldo_inicial_periodo = float(banca_inicial + retorno_anterior)
        
        datas_evolucao.append((primeira_data - timedelta(days=1)).strftime('%d/%m'))
        saldo_evolucao.append(round(saldo_inicial_periodo, 2))
        
        saldo_acumulado_grafico = saldo_inicial_periodo
        for aposta in apostas_periodo_evolucao:
            saldo_acumulado_grafico += float(aposta.retorno)
            datas_evolucao.append(aposta.data.strftime('%d/%m'))
            saldo_evolucao.append(round(saldo_acumulado_grafico, 2))

    desempenho_mercado_net = (
        apostas_filtradas_por_data.values('mercado')
        .annotate(total_retorno=Sum('retorno'))
        .order_by('-total_retorno')
    )
    
    desempenho_mercado_separado = (
        apostas_filtradas_por_data.values('mercado')
        .annotate(
            total_ganho=Coalesce(Sum(Case(When(resultado='GREEN', then='retorno'), output_field=DecimalField())), Decimal('0.0')),
            total_perdido=Coalesce(Sum(Case(When(resultado='RED', then='valor_apostado'), output_field=DecimalField())), Decimal('0.0')),
            total_investido=Sum('valor_apostado')
        ).order_by('-total_investido')[:10]
    )

    mercados_labels = [item['mercado'] for item in desempenho_mercado_separado]
    mercados_ganhos = [round(float(item['total_ganho']), 2) for item in desempenho_mercado_separado]
    mercados_perdidos = [round(float(item['total_perdido']), 2) for item in desempenho_mercado_separado]
    
    context = {
        'bancas': bancas,
        'banca_selecionada_id': banca_selecionada_id,
        'periodo': periodo,
        'data_inicio_str': data_inicio_str,
        'data_fim_str': data_fim_str,
        'banca_inicial': banca_inicial,
        'saldo_atual': saldo_atual,
        'lucro_prejuizo_total': lucro_prejuizo_total,
        'roi': roi,
        'total_apostado': total_apostado,
        'taxa_acerto': taxa_acerto,
        'odd_media': odd_media,
        'total_apostas': total_apostas,
        'ultimas_apostas': apostas_kpi.order_by('-data'),
        'dados_pie_chart_json': json.dumps([greens, reds]),
        'datas_evolucao_json': json.dumps(datas_evolucao),
        'saldo_evolucao_json': json.dumps(saldo_evolucao),
        'mercados_labels_json': json.dumps(mercados_labels),
        'mercados_ganhos_json': json.dumps(mercados_ganhos),
        'mercados_perdidos_json': json.dumps(mercados_perdidos),
        'desempenho_mercado_data': desempenho_mercado_net,
    }
    
    return render(request, 'app_analise/dashboard_apostas.html', context)

# -------------------------------------------------------------------------
#                                 ANALYSIS PANELS
# -------------------------------------------------------------------------

def painel_de_analise(request):
    todas_as_ligas_com_times = Liga.objects.prefetch_related('times').order_by('nome')
    time_a_id = request.GET.get('time_a')
    time_b_id = request.GET.get('time_b')

    context = {
        'todas_as_ligas_com_times': todas_as_ligas_com_times,
        'time_a_selecionado_id': time_a_id,
        'time_b_selecionado_id': time_b_id,
        'resultados': None
    }

    if time_a_id and time_b_id:
        try:
            analise_a = AnaliseTime.objects.get(time_id=time_a_id)
            analise_b = AnaliseTime.objects.get(time_id=time_b_id)
            
            medias_sofridas_a = calcular_medias_sofridas(analise_a, 'casa')
            medias_sofridas_b = calcular_medias_sofridas(analise_b, 'fora')
            
            xg_a = (analise_a.media_placar_casa_total + medias_sofridas_b['gols_total']) / 2
            xg_b = (analise_b.media_placar_fora_total + medias_sofridas_a['gols_total']) / 2
            xg_total_xg = xg_a + xg_b
            probabilidades_xg = {
                'over_0_5_gols': min(98, int(xg_total_xg * 40)), 'over_1_5_gols': min(95, int(xg_total_xg * 30)),
                'over_2_5_gols': min(95, int(xg_total_xg * 22)), 'btts_sim': min(95, int((xg_a / (xg_total_xg + 0.01)) * (xg_b / (xg_total_xg + 0.01)) * 200))
            }
            potencial_gols_4f = (analise_a.media_placar_casa_total + medias_sofridas_a['gols_total'] + analise_b.media_placar_fora_total + medias_sofridas_b['gols_total'])
            potencial_btts = analise_a.media_placar_casa_total + analise_b.media_placar_fora_total
            probabilidades_4f = {
                'over_0_5': min(98, int(potencial_gols_4f * 25)), 'over_1_5': min(95, int(potencial_gols_4f * 20)),
                'over_2_5': min(95, int(potencial_gols_4f * 15)), 'btts_sim': min(95, int(potencial_btts * 35))
            }
            total_finalizacoes = analise_a.media_finalizacao_casa_total + analise_b.media_finalizacao_fora_total
            total_escanteios = analise_a.media_escanteios_casa_total + analise_b.media_escanteios_fora_total
            total_chutes = analise_a.media_chutes_no_gol_casa_total + analise_b.media_chutes_no_gol_fora_total
            total_cartoes = analise_a.media_cartoes_amarelos_casa_total + analise_b.media_cartoes_amarelos_fora_total
            probabilidades_mercados_simples = {
                'over_22_5_finalizacoes': min(95, int(total_finalizacoes * 3)), 'over_24_5_finalizacoes': min(95, int(total_finalizacoes * 2.5)),
                'over_8_5_escanteios': min(95, int(total_escanteios * 7)), 'over_9_5_escanteios': min(95, int(total_escanteios * 6)),
                'over_7_5_chutes': min(95, int(total_chutes * 9)), 'over_8_5_chutes': min(95, int(total_chutes * 8)),
                'over_3_5_cartoes': min(95, int(total_cartoes * 18)), 'over_4_5_cartoes': min(95, int(total_cartoes * 15)),
            }

            potencial_gols_1T = (analise_a.media_placar_casa_1t + medias_sofridas_a['gols_1t'] + analise_b.media_placar_fora_1t + medias_sofridas_b['gols_1t'])
            potencial_gols_2T = (analise_a.media_placar_casa_2t + medias_sofridas_a['gols_2t'] + analise_b.media_placar_fora_2t + medias_sofridas_b['gols_2t'])
            prob_gols_1T = {'over_0_5': min(98, int(potencial_gols_1T * 55)), 'over_1_5': min(95, int(potencial_gols_1T * 20))}
            prob_gols_2T = {'over_0_5': min(98, int(potencial_gols_2T * 50)), 'over_1_5': min(95, int(potencial_gols_2T * 25))}
            total_finalizacoes_1T = analise_a.media_finalizacao_casa_1t + analise_b.media_finalizacao_fora_1t
            total_finalizacoes_2T = analise_a.media_finalizacao_casa_2t + analise_b.media_finalizacao_fora_2t
            prob_finalizacoes_1T = {'over_4_5': min(95, int(total_finalizacoes_1T * 8)), 'over_5_5': min(95, int(total_finalizacoes_1T * 6))}
            prob_finalizacoes_2T = {'over_5_5': min(95, int(total_finalizacoes_2T * 7)), 'over_6_5': min(95, int(total_finalizacoes_2T * 5))}
            total_chutes_1T = analise_a.media_chutes_no_gol_casa_1t + analise_b.media_chutes_no_gol_fora_1t
            total_chutes_2T = analise_a.media_chutes_no_gol_casa_2t + analise_b.media_chutes_no_gol_fora_2t
            prob_chutes_1T = {'over_1_5': min(95, int(total_chutes_1T * 25)), 'over_2_5': min(95, int(total_chutes_1T * 15))}
            prob_chutes_2T = {'over_2_5': min(95, int(total_chutes_2T * 20)), 'over_3_5': min(95, int(total_chutes_2T * 12))}
            total_escanteios_1T = analise_a.media_escanteios_casa_1t + analise_b.media_escanteios_fora_1t
            total_escanteios_2T = analise_a.media_escanteios_casa_2t + analise_b.media_escanteios_fora_2t
            prob_escanteios_1T = {'over_3_5': min(95, int(total_escanteios_1T * 12)), 'over_4_5': min(95, int(total_escanteios_1T * 10))}
            prob_escanteios_2T = {'over_4_5': min(95, int(total_escanteios_2T * 10)), 'over_5_5': min(95, int(total_escanteios_2T * 8))}
            total_cartoes_1T = analise_a.media_cartoes_amarelos_casa_1t + analise_b.media_cartoes_amarelos_fora_1t
            total_cartoes_2T = analise_a.media_cartoes_amarelos_casa_2t + analise_b.media_cartoes_amarelos_fora_2t
            prob_cartoes_1T = {'over_1_5': min(95, int(total_cartoes_1T * 30)), 'over_2_5': min(95, int(total_cartoes_1T * 18))}
            prob_cartoes_2T = {'over_1_5': min(95, int(total_cartoes_2T * 28)), 'over_2_5': min(95, int(total_cartoes_2T * 15))}

            resultados_finais = {
                'time_a': analise_a, 'time_b': analise_b,
                'medias_sofridas_a': medias_sofridas_a, 'medias_sofridas_b': medias_sofridas_b,
                'probabilidades_xg': probabilidades_xg,
                'probabilidades_4f': probabilidades_4f,
                'probabilidades_mercados_simples': probabilidades_mercados_simples,
                'prob_gols_1T': prob_gols_1T, 'prob_gols_2T': prob_gols_2T,
                'prob_finalizacoes_1T': prob_finalizacoes_1T, 'prob_finalizacoes_2T': prob_finalizacoes_2T,
                'prob_chutes_1T': prob_chutes_1T, 'prob_chutes_2T': prob_chutes_2T,
                'prob_escanteios_1T': prob_escanteios_1T, 'prob_escanteios_2T': prob_escanteios_2T,
                'prob_cartoes_1T': prob_cartoes_1T, 'prob_cartoes_2T': prob_cartoes_2T,
            }
            context['resultados'] = resultados_finais

        except AnaliseTime.DoesNotExist:
            context['erro'] = "Um ou ambos os times selecionados não possuem dados de análise."

    return render(request, 'app_analise/painel.html', context)

@login_required
def painel_eficiencia(request):
    liga_id = request.GET.get('liga')
    time_id = request.GET.get('time')
    mercado_selecionado = request.GET.get('mercado')
    tempo_selecionado = request.GET.get('tempo', 'todos')
    local = request.GET.get('local', 'todos')

    filtros_aplicados = any(f for f in [liga_id, time_id, mercado_selecionado, request.GET.get('tempo'), request.GET.get('local')] if f)

    if filtros_aplicados:
        analises_queryset = AnalisePreJogo.objects.exclude(foi_acerto__isnull=True).select_related('jogo', 'jogo__liga', 'jogo__time_casa', 'jogo__time_fora')

        if liga_id:
            analises_queryset = analises_queryset.filter(jogo__liga__id=liga_id)
        
        if time_id:
            if local == 'casa':
                analises_queryset = analises_queryset.filter(jogo__time_casa__id=time_id)
            elif local == 'fora':
                analises_queryset = analises_queryset.filter(jogo__time_fora__id=time_id)
            else:
                analises_queryset = analises_queryset.filter(Q(jogo__time_casa__id=time_id) | Q(jogo__time_fora__id=time_id))
        
        if tempo_selecionado == '1t':
            analises_queryset = analises_queryset.filter(mercado__icontains='(1T)')
        elif tempo_selecionado == '2t':
            analises_queryset = analises_queryset.filter(mercado__icontains='(2T)')
        elif tempo_selecionado == 'todos':
            analises_queryset = analises_queryset.exclude(mercado__icontains='(1T)').exclude(mercado__icontains='(2T)')

        if mercado_selecionado:
            palavras_chave = mercado_selecionado.replace('(', '').replace(')', '').split()
            for palavra in palavras_chave:
                analises_queryset = analises_queryset.filter(mercado__icontains=palavra)

    else:
        analises_queryset = AnalisePreJogo.objects.none()

    analises_queryset = analises_queryset.order_by('-foi_acerto', '-probabilidade_calculada')

    todas_as_ligas = Liga.objects.all().order_by('nome')
    todos_os_times = Time.objects.filter(liga_id=liga_id).order_by('nome') if liga_id else Time.objects.all().order_by('nome')
    mercados_brutos = AnalisePreJogo.objects.exclude(mercado__icontains='Gols Sofridos').values_list('mercado', flat=True).distinct()
    mercados_unicos = list(set(mercados_brutos))
    ordem_categorias = ['Gols', 'Ambos Marcam', 'Gols Sofridos', 'Finalizações', 'chutes no gol', 'Escanteios', 'Cartões']
    
    def sort_key(mercado):
        mercado_limpo = re.sub(r'^.*? marcar gol|^.*? sofrer gol|^.*? p/ ', '', mercado)
        for i, categoria in enumerate(ordem_categorias):
            if categoria.lower() in mercado_limpo.lower():
                return i
        return len(ordem_categorias)
    mercados_ordenados = sorted(mercados_unicos, key=sort_key)
    total_analises = analises_queryset.count()
    total_acertos = analises_queryset.filter(foi_acerto=True).count()
    taxa_acerto_geral = (total_acertos / total_analises) * 100 if total_analises > 0 else 0

    context = {
        'analises': analises_queryset,
        'total_analises': total_analises, 'total_acertos': total_acertos,
        'taxa_acerto_geral': taxa_acerto_geral, 'todas_as_ligas': todas_as_ligas,
        'todos_os_times': todos_os_times, 'todos_os_mercados': mercados_ordenados,
        'liga_selecionada_id': int(liga_id) if liga_id else None,
        'time_selecionado_id': int(time_id) if time_id else None,
        'mercado_selecionado_valor': mercado_selecionado,
        'local_selecionado': local, 'tempo_selecionado': tempo_selecionado,
        'primeira_carga': not filtros_aplicados,
    }
    return render(request, 'app_analise/painel_eficiencia.html', context)

@login_required
def tendencias_mercado(request):
    todas_as_ligas = Liga.objects.all().order_by('nome')
    selected_liga_id = request.GET.get('liga_id')
    
    times_data = []
    selected_liga = None
    times_da_liga = Time.objects.none() 

    if selected_liga_id:
        try:
            selected_liga = Liga.objects.get(id=selected_liga_id)
            times_da_liga = Time.objects.filter(liga=selected_liga).order_by('nome')
            
            for time in times_da_liga:
                stats = _get_team_stats_bundle(time)
                times_data.append({
                    'time': time,
                    'stats': stats
                })
        except Liga.DoesNotExist:
            pass 

    contexto = {
        'todas_as_ligas': todas_as_ligas,
        'selected_liga': selected_liga,
        'times_data': times_data,
        'times_da_liga': times_da_liga, 
    }
    return render(request, 'app_analise/tendencias_mercado.html', contexto)

@login_required
def explorador_dados(request):
    todas_as_ligas = Liga.objects.all().order_by('nome')
    jogos_encontrados = []
    total_jogos_no_filtro = 0

    liga_id = request.GET.get('liga')
    time_id = request.GET.get('time')
    local = request.GET.get('local', 'todos')
    tempo = request.GET.get('tempo', 'total')
    evento_base = request.GET.get('evento')
    condicao = request.GET.get('condicao')
    valor_str = request.GET.get('valor')
    tipo_analise = request.GET.get('tipo_analise', 'total')

    busca_realizada = bool(evento_base and (valor_str or evento_base == 'ambos_marcam'))

    if liga_id or time_id:
        jogos_base = Jogo.objects.all()
        if liga_id:
            jogos_base = jogos_base.filter(liga_id=liga_id)
        if time_id:
            if local == 'casa':
                jogos_base = jogos_base.filter(time_casa_id=time_id)
            elif local == 'fora':
                jogos_base = jogos_base.filter(time_fora_id=time_id)
            else: 
                jogos_base = jogos_base.filter(Q(time_casa_id=time_id) | Q(time_fora_id=time_id))

        total_jogos_no_filtro = jogos_base.count()

    if busca_realizada:
        jogos = Jogo.objects.all()
        if liga_id:
            jogos = jogos.filter(liga_id=liga_id)

        if time_id:
            if local == 'casa':
                jogos = jogos.filter(time_casa_id=time_id)
            elif local == 'fora':
                jogos = jogos.filter(time_fora_id=time_id)
            else:
                jogos = jogos.filter(Q(time_casa_id=time_id) | Q(time_fora_id=time_id))

        jogos_encontrados_qs = Jogo.objects.none()
        evento_chave = f"{evento_base}_{tempo}" if tempo != 'total' else f"{evento_base}_total"

        if evento_base == 'ambos_marcam':
            jogos_encontrados_qs = jogos.filter(placar_casa_total__gt=0, placar_fora_total__gt=0).order_by('-data')
        
        elif condicao and valor_str:
            valor_int = int(valor_str)
            
            if tipo_analise == 'individual' and time_id:
                map_individual = {
                    'gols_total': ('placar_casa_total', 'placar_fora_total'), 'finalizacoes_total': ('finalizacao_casa_total', 'finalizacao_fora_total'),
                    'chutes_no_gol_total': ('chutes_no_gol_casa_total', 'chutes_no_gol_fora_total'), 'escanteios_total': ('escanteios_casa_total', 'escanteios_fora_total'),
                    'gols_1t': ('placar_casa_1t', 'placar_fora_1t'), 'finalizacoes_1t': ('finalizacao_casa_1t', 'finalizacao_fora_1t'),
                    'chutes_no_gol_1t': ('chutes_no_gol_casa_1t', 'chutes_no_gol_fora_1t'), 'escanteios_1t': ('escanteios_casa_1t', 'escanteios_fora_1t'),
                    'gols_2t': ('placar_casa_2t', 'placar_fora_2t'), 'finalizacoes_2t': ('finalizacao_casa_2t', 'finalizacao_fora_2t'),
                    'chutes_no_gol_2t': ('chutes_no_gol_casa_2t', 'chutes_no_gol_fora_2t'), 'escanteios_2t': ('escanteios_casa_2t', 'escanteios_fora_2t'),
                }
                if evento_chave in map_individual:
                    casa_field, fora_field = map_individual[evento_chave]
                    jogos_encontrados_qs = jogos.annotate(valor_calculado=Case(When(time_casa_id=time_id, then=F(casa_field)),When(time_fora_id=time_id, then=F(fora_field)),default=Value(0), output_field=IntegerField())).filter(**{f'valor_calculado__{condicao}': valor_int}).order_by('-data')
            else: 
                map_total = {
                    'gols_total': Sum(F('placar_casa_total') + F('placar_fora_total')), 'finalizacoes_total': Sum(F('finalizacao_casa_total') + F('finalizacao_fora_total')),
                    'chutes_no_gol_total': Sum(F('chutes_no_gol_casa_total') + F('chutes_no_gol_fora_total')), 'escanteios_total': Sum(F('escanteios_casa_total') + F('escanteios_fora_total')),
                    'gols_1t': Sum(F('placar_casa_1t') + F('placar_fora_1t')), 'finalizacoes_1t': Sum(F('finalizacao_casa_1t') + F('finalizacao_fora_1t')),
                    'chutes_no_gol_1t': Sum(F('chutes_no_gol_casa_1t') + F('chutes_no_gol_fora_1t')), 'escanteios_1t': Sum(F('escanteios_casa_1t') + F('escanteios_fora_1t')),
                    'gols_2t': Sum(F('placar_casa_2t') + F('placar_fora_2t')), 'finalizacoes_2t': Sum(F('finalizacao_casa_2t') + F('finalizacao_fora_2t')),
                    'chutes_no_gol_2t': Sum(F('chutes_no_gol_casa_2t') + F('chutes_no_gol_fora_2t')), 'escanteios_2t': Sum(F('escanteios_casa_2t') + F('escanteios_fora_2t')),
                }
                db_expression = map_total.get(evento_chave)
                if db_expression:
                    jogos_encontrados_qs = jogos.annotate(valor_calculado=db_expression).filter(**{f'valor_calculado__{condicao}': valor_int}).order_by('-data')

        if 'jogos_encontrados_qs' in locals() and jogos_encontrados_qs.exists():
            pass

    times_para_filtro = Time.objects.filter(liga_id=liga_id).order_by('nome') if liga_id else Time.objects.all().order_by('nome')

    context = {
        'todas_as_ligas': todas_as_ligas, 'todos_os_times': times_para_filtro,
        'jogos_encontrados': jogos_encontrados_qs if 'jogos_encontrados_qs' in locals() and jogos_encontrados_qs else [],
        'total_jogos_no_filtro': total_jogos_no_filtro,
        'busca_realizada': busca_realizada,
        'liga_selecionada_id': int(liga_id) if liga_id else None,
        'time_selecionado_id': int(time_id) if time_id else None,
        'evento_selecionado': evento_base, 'condicao_selecionada': condicao,
        'valor_selecionado': valor_str, 'tipo_analise_selecionado': tipo_analise,
        'local_selecionado': local, 'tempo_selecionado': tempo,
    }
    return render(request, 'app_analise/explorador_dados.html', context)

@login_required
def lideres_mercado(request):
    liga_id = request.GET.get('liga')
    time_id = request.GET.get('time')
    local = request.GET.get('local', 'todos')
    mercado = request.GET.get('mercado')

    jogos_encontrados = []
    greens = []
    reds = []
    busca_realizada = bool(liga_id and time_id and mercado)

    if busca_realizada:
        jogos_queryset = Jogo.objects.all().filter(liga_id=liga_id)

        if local == 'casa':
            jogos_queryset = jogos_queryset.filter(time_casa_id=time_id)
        elif local == 'fora':
            jogos_queryset = jogos_queryset.filter(time_fora_id=time_id)
        else: 
            jogos_queryset = jogos_queryset.filter(Q(time_casa_id=time_id) | Q(time_fora_id=time_id))

        jogos_encontrados = list(jogos_queryset.order_by('-data'))

        for jogo in jogos_encontrados:
            time_selecionado_foi_casa = (jogo.time_casa_id == int(time_id))

            if mercado in ['finalizacoes', 'finalizacoes_e_chutes']:
                if time_selecionado_foi_casa:
                    jogo.venceu_finalizacoes = jogo.finalizacao_casa_total > jogo.finalizacao_fora_total
                else: 
                    jogo.venceu_finalizacoes = jogo.finalizacao_fora_total > jogo.finalizacao_casa_total
            
            if mercado in ['chutes_no_gol', 'finalizacoes_e_chutes']:
                if time_selecionado_foi_casa:
                    jogo.venceu_chutes = jogo.chutes_no_gol_casa_total > jogo.chutes_no_gol_fora_total
                else:
                    jogo.venceu_chutes = jogo.chutes_no_gol_fora_total > jogo.chutes_no_gol_casa_total

    if busca_realizada:
        if mercado == 'finalizacoes':
            greens = [j for j in jogos_encontrados if hasattr(j, 'venceu_finalizacoes') and j.venceu_finalizacoes]
            reds = [j for j in jogos_encontrados if hasattr(j, 'venceu_finalizacoes') and not j.venceu_finalizacoes]
        elif mercado == 'chutes_no_gol':
            greens = [j for j in jogos_encontrados if hasattr(j, 'venceu_chutes') and j.venceu_chutes]
            reds = [j for j in jogos_encontrados if hasattr(j, 'venceu_chutes') and not j.venceu_chutes]
        elif mercado == 'finalizacoes_e_chutes':
            greens = [j for j in jogos_encontrados if hasattr(j, 'venceu_finalizacoes') and j.venceu_finalizacoes and hasattr(j, 'venceu_chutes') and j.venceu_chutes]
            reds = [j for j in jogos_encontrados if not (hasattr(j, 'venceu_finalizacoes') and j.venceu_finalizacoes and hasattr(j, 'venceu_chutes') and j.venceu_chutes)]

    times_para_filtro = Time.objects.filter(liga_id=liga_id).order_by('nome') if liga_id else Time.objects.all().order_by('nome')

    context = {
        'todas_as_ligas': Liga.objects.all().order_by('nome'),
        'todos_os_times': times_para_filtro,
        'greens': greens,
        'reds': reds,
        'busca_realizada': busca_realizada,
        'liga_selecionada_id': int(liga_id) if liga_id else None,
        'time_selecionado_id': int(time_id) if time_id else None,
        'local_selecionado': local,
        'mercado_selecionado': mercado,
    }
    return render(request, 'app_analise/lideres_mercado.html', context)

def analisar_probabilidades(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        time_casa_id = data.get('time_casa_id')
        time_fora_id = data.get('time_fora_id')
        estatistica = data.get('estatistica') 

        try:
            time_casa = Time.objects.get(id=time_casa_id)
            time_fora = Time.objects.get(id=time_fora_id)
        except Time.DoesNotExist:
            return JsonResponse({'error': 'Time não encontrado'}, status=404)

        mapa_estatisticas = {
            'gols': {'campo': 'placar', 'desc': 'Gols', 'limites': [1, 2, 3]},
            'finalizacoes': {'campo': 'finalizacao', 'desc': 'Finalizações', 'limites': [5, 7, 9, 11, 13, 15]},
            'chutes_no_gol': {'campo': 'chutes_no_gol', 'desc': 'Chutes no Gol', 'limites': [1, 2, 3, 4, 5]},
            'escanteios': {'campo': 'escanteios', 'desc': 'Escanteios', 'limites': [3, 4, 5, 6, 7]},
            'cartoes': {'campo': 'cartoes_amarelos', 'desc': 'Cartões Amarelos', 'limites': [1, 2, 3]},
        }

        config = mapa_estatisticas.get(estatistica)
        if not config:
            return JsonResponse({'error': 'Estatística inválida'}, status=400)

        resultados_casa = []
        resultados_fora = []

        jogos_casa_db = Jogo.objects.filter(time_casa=time_casa)
        total_jogos_casa = jogos_casa_db.count()
        if total_jogos_casa > 0:
            for tempo in ['1t', '2t', 'total']:
                for limite in config['limites']:
                    campo_casa_fez = f"{config['campo']}_casa_{tempo}"
                    jogos_evento_fez = jogos_casa_db.filter(**{f'{campo_casa_fez}__gte': limite}).count()
                    prob_nao_fez = (1 - (jogos_evento_fez / total_jogos_casa)) * 100
                    if prob_nao_fez >= 90:
                        resultados_casa.append({'prob': prob_nao_fez, 'desc': f"NÃO fez {limite} ou mais {config['desc']} ({tempo})", 'stat': f"{jogos_evento_fez}/{total_jogos_casa}"})

                    campo_casa_sofreu = f"{config['campo']}_fora_{tempo}"
                    jogos_evento_sofreu = jogos_casa_db.filter(**{f'{campo_casa_sofreu}__gte': limite}).count()
                    prob_nao_sofreu = (1 - (jogos_evento_sofreu / total_jogos_casa)) * 100
                    if prob_nao_sofreu >= 90:
                        resultados_casa.append({'prob': prob_nao_sofreu, 'desc': f"NÃO sofreu {limite} ou mais {config['desc']} ({tempo})", 'stat': f"{jogos_evento_sofreu}/{total_jogos_casa}"})
        
        jogos_fora_db = Jogo.objects.filter(time_fora=time_fora)
        total_jogos_fora = jogos_fora_db.count()
        if total_jogos_fora > 0:
            for tempo in ['1t', '2t', 'total']:
                for limite in config['limites']:
                    campo_fora_fez = f"{config['campo']}_fora_{tempo}"
                    jogos_evento_fez = jogos_fora_db.filter(**{f'{campo_fora_fez}__gte': limite}).count()
                    prob_nao_fez = (1 - (jogos_evento_fez / total_jogos_fora)) * 100
                    if prob_nao_fez >= 90:
                        resultados_fora.append({'prob': prob_nao_fez, 'desc': f"NÃO fez {limite} ou mais {config['desc']} ({tempo})", 'stat': f"{jogos_evento_fez}/{total_jogos_fora}"})
                    
                    campo_fora_sofreu = f"{config['campo']}_casa_{tempo}"
                    jogos_evento_sofreu = jogos_fora_db.filter(**{f'{campo_fora_sofreu}__gte': limite}).count()
                    prob_nao_sofreu = (1 - (jogos_evento_sofreu / total_jogos_fora)) * 100
                    if prob_nao_sofreu >= 90:
                        resultados_fora.append({'prob': prob_nao_sofreu, 'desc': f"NÃO sofreu {limite} ou mais {config['desc']} ({tempo})", 'stat': f"{jogos_evento_sofreu}/{total_jogos_fora}"})

        resultados_casa.sort(key=lambda x: x['prob'], reverse=True)
        resultados_fora.sort(key=lambda x: x['prob'], reverse=True)

        resultados_casa_final = [{'probabilidade': r['prob'], 'descricao': r['desc'], 'estatistica': r['stat']} for r in resultados_casa]
        resultados_fora_final = [{'probabilidade': r['prob'], 'descricao': r['desc'], 'estatistica': r['stat']} for r in resultados_fora]

        return JsonResponse({
            'time_casa': time_casa.nome,
            'resultados_casa': resultados_casa_final[:3],
            'time_fora': time_fora.nome,
            'resultados_fora': resultados_fora_final[:3],
        })

    return JsonResponse({'error': 'Método inválido'}, status=400)

def teste_card_view(request, time_a_id, time_b_id):
    contexto = {}
    try:
        analise_a = AnaliseTime.objects.get(time_id=time_a_id)
        analise_b = AnaliseTime.objects.get(time_id=time_b_id)
        
        medias_sofridas_a = calcular_medias_sofridas(analise_a, 'casa')
        medias_sofridas_b = calcular_medias_sofridas(analise_b, 'fora')
        
        stats_data = {
            'time_a': {'gols_marcados_1t': analise_a.media_placar_casa_1t, 'gols_marcados_2t': analise_a.media_placar_casa_2t, 'gols_sofridos_1t': medias_sofridas_a.get('gols_1t', 0), 'gols_sofridos_2t': medias_sofridas_a.get('gols_2t', 0), 'finalizacoes_marcados_1t': analise_a.media_finalizacao_casa_1t, 'finalizacoes_marcados_2t': analise_a.media_finalizacao_casa_2t, 'finalizacoes_sofridos_1t': medias_sofridas_a.get('finalizacoes_1t', 0), 'finalizacoes_sofridos_2t': medias_sofridas_a.get('finalizacoes_2t', 0), 'chutes_marcados_1t': analise_a.media_chutes_no_gol_casa_1t, 'chutes_marcados_2t': analise_a.media_chutes_no_gol_casa_2t, 'chutes_sofridos_1t': medias_sofridas_a.get('chutes_1t', 0), 'chutes_sofridos_2t': medias_sofridas_a.get('chutes_2t', 0), 'escanteios_marcados_1t': analise_a.media_escanteios_casa_1t, 'escanteios_marcados_2t': analise_a.media_escanteios_casa_2t, 'escanteios_sofridos_1t': medias_sofridas_a.get('escanteios_1t', 0), 'escanteios_sofridos_2t': medias_sofridas_a.get('escanteios_2t', 0), 'cartoes_marcados_1t': analise_a.media_cartoes_amarelos_casa_1t, 'cartoes_marcados_2t': analise_a.media_cartoes_amarelos_casa_2t, 'cartoes_sofridos_1t': medias_sofridas_a.get('cartoes_1t', 0), 'cartoes_sofridos_2t': medias_sofridas_a.get('cartoes_2t', 0)},
            'time_b': {'gols_marcados_1t': analise_b.media_placar_fora_1t, 'gols_marcados_2t': analise_b.media_placar_fora_2t, 'gols_sofridos_1t': medias_sofridas_b.get('gols_1t', 0), 'gols_sofridos_2t': medias_sofridas_b.get('gols_2t', 0), 'finalizacoes_marcados_1t': analise_b.media_finalizacao_fora_1t, 'finalizacoes_marcados_2t': analise_b.media_finalizacao_fora_2t, 'finalizacoes_sofridos_1t': medias_sofridas_b.get('finalizacoes_1t', 0), 'finalizacoes_sofridos_2t': medias_sofridas_b.get('finalizacoes_2t', 0), 'chutes_marcados_1t': analise_b.media_chutes_no_gol_fora_1t, 'chutes_marcados_2t': analise_b.media_chutes_no_gol_fora_2t, 'chutes_sofridos_1t': medias_sofridas_b.get('chutes_1t', 0), 'chutes_sofridos_2t': medias_sofridas_b.get('chutes_2t', 0), 'escanteios_marcados_1t': analise_b.media_escanteios_fora_1t, 'escanteios_marcados_2t': analise_b.media_escanteios_fora_2t, 'escanteios_sofridos_1t': medias_sofridas_b.get('escanteios_1t', 0), 'escanteios_sofridos_2t': medias_sofridas_b.get('escanteios_2t', 0), 'cartoes_marcados_1t': analise_b.media_cartoes_amarelos_fora_1t, 'cartoes_marcados_2t': analise_b.media_cartoes_amarelos_fora_2t, 'cartoes_sofridos_1t': medias_sofridas_b.get('cartoes_1t', 0), 'cartoes_sofridos_2t': medias_sofridas_b.get('cartoes_2t', 0)}
        }
        contexto['stats_json'] = mark_safe(json.dumps(stats_data))
    except AnaliseTime.DoesNotExist:
        contexto['erro'] = "Dados não encontrados para um dos times."

    return render(request, 'app_analise/teste_card.html', contexto)

def rankings_view(request):
    todas_as_ligas = Liga.objects.all()
    contexto = {'todas_as_ligas': todas_as_ligas}
    liga_id = request.GET.get('liga_id')

    if liga_id:
        try:
            liga_selecionada = Liga.objects.get(id=liga_id)
            times_da_liga = Time.objects.filter(liga=liga_selecionada)
            
            lideres_gols_casa, lideres_gols_fora = [], []
            lideres_sofridos_casa, lideres_sofridos_fora = [], []
            melhores_defesas_casa, melhores_defesas_fora = [], []
            piores_ataques_casa, piores_ataques_fora = [], []
            
            for time in times_da_liga:
                jogos_casa = Jogo.objects.filter(time_casa=time)
                total_jogos_casa = jogos_casa.count()
                if total_jogos_casa > 0:
                    jogos_marcando_casa = jogos_casa.filter(placar_casa_total__gt=0).count()
                    jogos_sofrendo_casa = jogos_casa.filter(placar_fora_total__gt=0).count()
                    
                    total_gols_marcados_casa = jogos_casa.aggregate(total_gols=Sum('placar_casa_total'))['total_gols'] or 0
                    
                    pct_marcando_casa = (jogos_marcando_casa / total_jogos_casa) * 100
                    pct_sofrendo_casa = (jogos_sofrendo_casa / total_jogos_casa) * 100
                    
                    lideres_gols_casa.append({'nome': time.nome, 'jogos_com_evento': jogos_marcando_casa, 'total_jogos': total_jogos_casa, 'percentual': pct_marcando_casa})
                    lideres_sofridos_casa.append({'nome': time.nome, 'jogos_com_evento': jogos_sofrendo_casa, 'total_jogos': total_jogos_casa, 'percentual': pct_sofrendo_casa})
                    melhores_defesas_casa.append({'nome': time.nome, 'jogos_com_evento': jogos_sofrendo_casa, 'total_jogos': total_jogos_casa, 'percentual': pct_sofrendo_casa})
                    
                    piores_ataques_casa.append({
                        'nome': time.nome, 
                        'jogos_com_evento': jogos_marcando_casa, 
                        'total_jogos': total_jogos_casa, 
                        'percentual': pct_marcando_casa,
                        'total_gols_marcados': total_gols_marcados_casa
                    })

                jogos_fora = Jogo.objects.filter(time_fora=time)
                total_jogos_fora = jogos_fora.count()
                if total_jogos_fora > 0:
                    jogos_marcando_fora = jogos_fora.filter(placar_fora_total__gt=0).count()
                    jogos_sofrendo_fora = jogos_fora.filter(placar_casa_total__gt=0).count()
                    
                    total_gols_marcados_fora = jogos_fora.aggregate(total_gols=Sum('placar_fora_total'))['total_gols'] or 0
                    
                    pct_marcando_fora = (jogos_marcando_fora / total_jogos_fora) * 100
                    pct_sofrendo_fora = (jogos_sofrendo_fora / total_jogos_fora) * 100
                    
                    lideres_gols_fora.append({'nome': time.nome, 'jogos_com_evento': jogos_marcando_fora, 'total_jogos': total_jogos_fora, 'percentual': pct_marcando_fora})
                    lideres_sofridos_fora.append({'nome': time.nome, 'jogos_com_evento': jogos_sofrendo_fora, 'total_jogos': total_jogos_fora, 'percentual': pct_sofrendo_fora})
                    melhores_defesas_fora.append({'nome': time.nome, 'jogos_com_evento': jogos_sofrendo_fora, 'total_jogos': total_jogos_fora, 'percentual': pct_sofrendo_fora})

                    piores_ataques_fora.append({
                        'nome': time.nome, 
                        'jogos_com_evento': jogos_marcando_fora, 
                        'total_jogos': total_jogos_fora, 
                        'percentual': pct_marcando_fora,
                        'total_gols_marcados': total_gols_marcados_fora 
                    })

            contexto['lideres_gols_casa'] = sorted(lideres_gols_casa, key=lambda x: x['percentual'], reverse=True)[:10]
            contexto['lideres_gols_fora'] = sorted(lideres_gols_fora, key=lambda x: x['percentual'], reverse=True)[:10]
            contexto['lideres_sofridos_casa'] = sorted(lideres_sofridos_casa, key=lambda x: x['percentual'], reverse=True)[:10]
            contexto['lideres_sofridos_fora'] = sorted(lideres_sofridos_fora, key=lambda x: x['percentual'], reverse=True)[:10]
            contexto['melhores_defesas_casa'] = sorted(melhores_defesas_casa, key=lambda x: x['percentual'])[:5]
            contexto['melhores_defesas_fora'] = sorted(melhores_defesas_fora, key=lambda x: x['percentual'])[:5]
            
            contexto['piores_ataques_casa'] = sorted(piores_ataques_casa, key=lambda x: x['percentual'])[:5]
            contexto['piores_ataques_fora'] = sorted(piores_ataques_fora, key=lambda x: x['percentual'])[:5]
            
            contexto['liga_selecionada'] = liga_selecionada
        except Liga.DoesNotExist:
            contexto['erro'] = 'Liga não encontrada.'

    return render(request, 'app_analise/rankings.html', contexto)

def ranking_view(request):
    todas_as_ligas = Liga.objects.all().order_by('nome')
    
    opcoes_ranking = {
        'Nome do Time (A-Z)': 'time__nome',
        'Gols (1T)': '-media_placar_geral_1t', 'Gols (2T)': '-media_placar_geral_2t', 'Gols (Total)': '-media_placar_geral_total',
        'Finalizações (1T)': '-media_finalizacao_geral_1t', 'Finalizações (2T)': '-media_finalizacao_geral_2t', 'Finalizações (Total)': '-media_finalizacao_geral_total',
        'Chutes no Gol (1T)': '-media_chutes_no_gol_geral_1t', 'Chutes no Gol (2T)': '-media_chutes_no_gol_geral_2t', 'Chutes no Gol (Total)': '-media_chutes_no_gol_geral_total',
        'Escanteios (1T)': '-media_escanteios_geral_1t', 'Escanteios (2T)': '-media_escanteios_geral_2t', 'Escanteios (Total)': '-media_escanteios_geral_total',
        'Cartões Amarelos (1T)': '-media_cartoes_amarelos_geral_1t', 'Cartões Amarelos (2T)': '-media_cartoes_amarelos_geral_2t', 'Cartões Amarelos (Total)': '-media_cartoes_amarelos_geral_total',
    }

    liga_selecionada_id = request.GET.get('liga')
    ordenar_por = request.GET.get('ordenar_por', '-media_placar_geral_total')
    local_filtro = request.GET.get('local', 'geral') 

    campo_ordenacao = ordenar_por
    if local_filtro == 'casa':
        campo_ordenacao = ordenar_por.replace('geral', 'casa')
    elif local_filtro == 'fora':
        campo_ordenacao = ordenar_por.replace('geral', 'fora')

    analises = AnaliseTime.objects.select_related('liga', 'time').all()

    if liga_selecionada_id:
        analises = analises.filter(liga_id=liga_selecionada_id)
    
    analises = analises.order_by(campo_ordenacao)

    for a in analises:
        nome_atributo = campo_ordenacao.lstrip('-')
        a.valor_ranqueado = getattr(a, nome_atributo, 0)

    context = {
        'analises': analises,
        'ligas': todas_as_ligas,
        'opcoes_ranking': opcoes_ranking,
        'ordenar_por_selecionado': ordenar_por,
        'liga_selecionada_id': liga_selecionada_id,
        'local_selecionado': local_filtro, 
    }
    return render(request, 'app_analise/ranking.html', context)

def rankings_page(request):
    return render(request, 'app_analise/rankings.html')

# -------------------------------------------------------------------------
#                                 MANAGEMENT (CRUD)
# -------------------------------------------------------------------------

def cadastrar_liga(request):
    if request.method == 'POST':
        form = LigaForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('app_analise:dashboard')
    else:
        form = LigaForm()
    return render(request, 'app_analise/cadastrar_generico.html', {'form': form, 'titulo': 'Cadastrar Nova Liga'})

def cadastrar_time(request):
    if request.method == 'POST':
        form = TimeForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('app_analise:dashboard')
    else:
        form = TimeForm()
    return render(request, 'app_analise/cadastrar_generico.html', {'form': form, 'titulo': 'Cadastrar Novo Time'})

def cadastrar_jogo(request):
    if request.method == 'POST':
        form = JogoForm(request.POST)
        if form.is_valid():
            form.save() 
            recalcular_analise_completa()
            return redirect('app_analise:dashboard')
        else:
            liga_id = request.POST.get('liga')
            if liga_id:
                times = Time.objects.filter(liga_id=liga_id).order_by('nome')
                form.fields['time_casa'].queryset = times
                form.fields['time_fora'].queryset = times
    else:
        form = JogoForm()
    return render(request, 'app_analise/cadastrar_jogo.html', {'form': form})

def lancamento_aposta_view(request):
    if request.method == 'POST':
        form = ApostaForm(request.POST)
        if form.is_valid():
            form.save() 
            messages.success(request, "Aposta lançada com sucesso!")
            return redirect('app_analise:home') 
    else:
        form = ApostaForm()

    contexto = {
        'form': form,
    }
    return render(request, 'app_analise/lancamento_aposta.html', contexto)

def editar_aposta_view(request, aposta_id):
    aposta = get_object_or_404(Aposta, id=aposta_id)
    if request.method == 'POST':
        form = ApostaForm(request.POST, instance=aposta)
        if form.is_valid():
            form.save()
            return redirect('app_analise:dashboard_apostas')
    else:
        form = ApostaForm(instance=aposta)
    
    context = {
        'form': form,
        'titulo': 'Editar Aposta' 
    }
    return render(request, 'app_analise/lancamento_aposta.html', context)

def deletar_aposta_view(request, aposta_id):
    aposta = get_object_or_404(Aposta, id=aposta_id)
    if request.method == 'POST':
        aposta.delete()
        return redirect('app_analise:dashboard_apostas')
    return render(request, 'app_analise/aposta_confirm_delete.html', {'aposta': aposta})

def gerenciar_bancas_view(request):
    bancas = Banca.objects.all().order_by('nome')
    return render(request, 'app_analise/gerenciar_bancas.html', {'bancas': bancas})

def criar_banca_view(request):
    if request.method == 'POST':
        form = BancaForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('app_analise:gerenciar_bancas')
    else:
        form = BancaForm()
    return render(request, 'app_analise/banca_form.html', {'form': form, 'titulo': 'Criar Nova Banca'})

def editar_banca_view(request, banca_id):
    banca = get_object_or_404(Banca, id=banca_id)
    if request.method == 'POST':
        form = BancaForm(request.POST, instance=banca)
        if form.is_valid():
            form.save()
            return redirect('app_analise:gerenciar_bancas')
    else:
        form = BancaForm(instance=banca)
    return render(request, 'app_analise/banca_form.html', {'form': form, 'titulo': f'Editar Banca: {banca.nome}'})

def deletar_banca_view(request, banca_id):
    banca = get_object_or_404(Banca, id=banca_id)
    if request.method == 'POST':
        banca.delete()
        return redirect('app_analise:gerenciar_bancas')
    return render(request, 'app_analise/banca_confirm_delete.html', {'banca': banca})

def gerenciar_mercados_view(request):
    if request.method == 'POST':
        form = MercadoForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('app_analise:gerenciar_mercados')
    else:
        form = MercadoForm()

    mercados = Mercado.objects.all()
    contexto = {
        'form': form,
        'mercados': mercados
    }
    return render(request, 'app_analise/gerenciar_mercados.html', contexto)

def deletar_mercado_view(request, mercado_id):
    mercado = get_object_or_404(Mercado, id=mercado_id)
    if request.method == 'POST':
        mercado.delete()
        return redirect('app_analise:gerenciar_mercados')
    return redirect('app_analise:gerenciar_mercados')

def adicionar_liga(request):
    if request.method == 'POST':
        nome_da_liga = request.POST.get('nome_liga')
        if nome_da_liga:
            nova_liga = Liga(nome=nome_da_liga)
            nova_liga.save()
            messages.success(request, f'A liga "{nome_da_liga}" foi cadastrada com sucesso!')
            return redirect('app_analise:adicionar_liga')
        else:
            messages.error(request, 'O nome da liga não pode estar vazio.')
    return render(request, 'app_analise/adicionar_liga.html')

def gerenciar_ligas(request):
    todas_as_ligas = Liga.objects.all()
    contexto = {
        'todas_as_ligas': todas_as_ligas
    }
    return render(request, 'app_analise/gerenciar_ligas.html', contexto)

def adicionar_time(request, liga_id):
    liga = get_object_or_404(Liga, id=liga_id)
    if request.method == 'POST':
        nome_do_time = request.POST.get('nome_time')
        if nome_do_time:
            if not Time.objects.filter(nome=nome_do_time, liga=liga).exists():
                novo_time = Time(nome=nome_do_time, liga=liga)
                novo_time.save()
                messages.success(request, f'Time "{nome_do_time}" adicionado com sucesso!')
            else:
                messages.error(request, f'O time "{nome_do_time}" já existe nesta liga.')
        return redirect('app_analise:adicionar_time', liga_id=liga.id)
    times_da_liga = Time.objects.filter(liga=liga)
    contexto = {
        'liga': liga,
        'times_da_liga': times_da_liga
    }
    return render(request, 'app_analise/adicionar_time.html', contexto)

def adicionar_jogo(request):
    if request.method == 'POST':
        liga_id = request.POST.get('liga')
        
        time_casa_id = request.POST.get('time_casa') or request.POST.get('time_casa_id')
        time_fora_id = request.POST.get('time_fora') or request.POST.get('time_fora_id')
        
        espn_game_id = request.POST.get('espn_game_id')
        liga_slug = request.POST.get('liga_slug_form') 
        data_raspagem = request.POST.get('data_raspagem_form') 

        liga = get_object_or_404(Liga, id=liga_id)
        time_casa = get_object_or_404(Time, id=time_casa_id)
        time_fora = get_object_or_404(Time, id=time_fora_id)

        novo_jogo = Jogo(
            espn_id=espn_game_id, 
            liga=liga,
            rodada=int(request.POST.get('rodada') or 0),
            data=request.POST.get('data'),
            time_casa=time_casa,
            time_fora=time_fora,

            placar_casa_1t=int(request.POST.get('placar_casa_1t') or 0),
            placar_fora_1t=int(request.POST.get('placar_fora_1t') or 0),
            finalizacao_casa_1t=int(request.POST.get('finalizacao_casa_1t') or 0),
            finalizacao_fora_1t=int(request.POST.get('finalizacao_fora_1t') or 0),
            chutes_no_gol_casa_1t=int(request.POST.get('chutes_no_gol_casa_1t') or 0),
            chutes_no_gol_fora_1t=int(request.POST.get('chutes_no_gol_fora_1t') or 0),
            escanteios_casa_1t=int(request.POST.get('escanteios_casa_1t') or 0),
            escanteios_fora_1t=int(request.POST.get('escanteios_fora_1t') or 0),
            cartoes_amarelos_casa_1t=int(request.POST.get('cartoes_amarelos_casa_1t') or 0),
            cartoes_amarelos_fora_1t=int(request.POST.get('cartoes_amarelos_fora_1t') or 0),

            placar_casa_2t=int(request.POST.get('placar_casa_2t') or 0),
            placar_fora_2t=int(request.POST.get('placar_fora_2t') or 0),
            finalizacao_casa_2t=int(request.POST.get('finalizacao_casa_2t') or 0),
            finalizacao_fora_2t=int(request.POST.get('finalizacao_fora_2t') or 0),
            chutes_no_gol_casa_2t=int(request.POST.get('chutes_no_gol_casa_2t') or 0),
            chutes_no_gol_fora_2t=int(request.POST.get('chutes_no_gol_fora_2t') or 0),
            escanteios_casa_2t=int(request.POST.get('escanteios_casa_2t') or 0),
            escanteios_fora_2t=int(request.POST.get('escanteios_fora_2t') or 0),
            cartoes_amarelos_casa_2t=int(request.POST.get('cartoes_amarelos_casa_2t') or 0),
            cartoes_amarelos_fora_2t=int(request.POST.get('cartoes_amarelos_fora_2t') or 0),
        )

        novo_jogo.placar_casa_total = int(novo_jogo.placar_casa_1t or 0) + int(novo_jogo.placar_casa_2t or 0)
        novo_jogo.placar_fora_total = int(novo_jogo.placar_fora_1t or 0) + int(novo_jogo.placar_fora_2t or 0)
        novo_jogo.finalizacao_casa_total = int(novo_jogo.finalizacao_casa_1t or 0) + int(novo_jogo.finalizacao_casa_2t or 0)
        novo_jogo.finalizacao_fora_total = int(novo_jogo.finalizacao_fora_1t or 0) + int(novo_jogo.finalizacao_fora_2t or 0)
        novo_jogo.chutes_no_gol_casa_total = int(novo_jogo.chutes_no_gol_casa_1t or 0) + int(novo_jogo.chutes_no_gol_casa_2t or 0)
        novo_jogo.chutes_no_gol_fora_total = int(novo_jogo.chutes_no_gol_fora_1t or 0) + int(novo_jogo.chutes_no_gol_fora_2t or 0)
        novo_jogo.escanteios_casa_total = int(novo_jogo.escanteios_casa_1t or 0) + int(novo_jogo.escanteios_casa_2t or 0)
        novo_jogo.escanteios_fora_total = int(novo_jogo.escanteios_fora_1t or 0) + int(novo_jogo.escanteios_fora_2t or 0)
        novo_jogo.cartoes_amarelos_casa_total = int(novo_jogo.cartoes_amarelos_casa_1t or 0) + int(novo_jogo.cartoes_amarelos_casa_2t or 0)
        novo_jogo.cartoes_amarelos_fora_total = int(novo_jogo.cartoes_amarelos_fora_1t or 0) + int(novo_jogo.cartoes_amarelos_fora_2t or 0)
        
        novo_jogo.save()

        try:
            atualizar_estatisticas_do_jogo(novo_jogo)
        except NameError:
            pass 

        messages.success(request, f'Jogo {time_casa.nome} vs {time_fora.nome} salvo com sucesso!')
        
        if liga_slug and data_raspagem:
            redirect_url = reverse('app_analise:scanner-buscar')
            return redirect(f'{redirect_url}?liga_slug={liga_slug}&data_raspagem={data_raspagem}')
        else:
            return redirect('app_analise:adicionar_jogo')

    else:
        todas_as_ligas = Liga.objects.all()
        contexto = {
            'todas_as_ligas': todas_as_ligas
        }
        return render(request, 'app_analise/adicionar_jogo.html', contexto)

def adicionar_jogos_em_lote_view(request):
    if request.method == 'POST':
        indices_selecionados = request.POST.getlist('selected_games')
        sucessos = 0
        erros = 0
        
        if not indices_selecionados:
            messages.warning(request, "Nenhum jogo selecionado.")
            return redirect('app_analise:scanner-buscar')

        for index in indices_selecionados:
            try:
                def get_int(name):
                    chave_completa = f'{name}_{index}'
                    valor = request.POST.get(chave_completa)
                    if valor is None or valor == '': return 0
                    try: return int(valor)
                    except (ValueError, TypeError): return 0

                espn_id = request.POST.get(f'espn_game_id_{index}')
                liga_id = request.POST.get(f'liga_{index}')
                data_jogo = request.POST.get(f'data_{index}')
                time_casa_id = request.POST.get(f'time_casa_{index}')
                time_fora_id = request.POST.get(f'time_fora_{index}')
                rodada = request.POST.get(f'rodada_{index}')
                
                if not all([liga_id, time_casa_id, time_fora_id, data_jogo]): continue 
                if Jogo.objects.filter(espn_id=espn_id).exists(): continue

                liga = get_object_or_404(Liga, id=liga_id)
                time_casa = get_object_or_404(Time, id=time_casa_id)
                time_fora = get_object_or_404(Time, id=time_fora_id)

                pc1 = get_int('placar_casa_1t')
                pf1 = get_int('placar_fora_1t')
                fc1 = get_int('finalizacao_casa_1t')
                ff1 = get_int('finalizacao_fora_1t')
                cgc1 = get_int('chutes_no_gol_casa_1t')
                cgf1 = get_int('chutes_no_gol_fora_1t')
                ec1 = get_int('escanteios_casa_1t')
                ef1 = get_int('escanteios_fora_1t')
                cac1 = get_int('cartoes_amarelos_casa_1t')
                caf1 = get_int('cartoes_amarelos_fora_1t')

                pc2_partial = get_int('placar_casa_2t')
                pf2_partial = get_int('placar_fora_2t')
                fc2 = get_int('finalizacao_casa_2t')
                ff2 = get_int('finalizacao_fora_2t')
                cgc2 = get_int('chutes_no_gol_casa_2t')
                cgf2 = get_int('chutes_no_gol_fora_2t')
                ec2 = get_int('escanteios_casa_2t')
                ef2 = get_int('escanteios_fora_2t')
                cac2 = get_int('cartoes_amarelos_casa_2t')
                caf2 = get_int('cartoes_amarelos_fora_2t')

                pc_total = pc1 + pc2_partial
                pf_total = pf1 + pf2_partial
                fc_total = fc1 + fc2
                ff_total = ff1 + ff2
                cgc_total = cgc1 + cgc2
                cgf_total = cgf1 + cgf2
                ec_total = ec1 + ec2
                ef_total = ef1 + ef2
                cac_total = cac1 + cac2
                caf_total = caf1 + caf2

                novo_jogo = Jogo.objects.create(
                    espn_id=espn_id,
                    liga=liga,
                    data=data_jogo,
                    time_casa=time_casa,
                    time_fora=time_fora,
                    rodada=rodada,
                    
                    placar_casa_1t=pc1, placar_fora_1t=pf1,
                    finalizacao_casa_1t=fc1, finalizacao_fora_1t=ff1,
                    chutes_no_gol_casa_1t=cgc1, chutes_no_gol_fora_1t=cgf1,
                    escanteios_casa_1t=ec1, escanteios_fora_1t=ef1,
                    cartoes_amarelos_casa_1t=cac1, cartoes_amarelos_fora_1t=caf1,
                    
                    placar_casa_2t=pc2_partial, placar_fora_2t=pf2_partial,
                    finalizacao_casa_2t=fc2, finalizacao_fora_2t=ff2,
                    chutes_no_gol_casa_2t=cgc2, chutes_no_gol_fora_2t=cgf2,
                    escanteios_casa_2t=ec2, escanteios_fora_2t=ef2,
                    cartoes_amarelos_casa_2t=cac2, cartoes_amarelos_fora_2t=caf2,

                    placar_casa_total=pc_total, placar_fora_total=pf_total,
                    finalizacao_casa_total=fc_total, finalizacao_fora_total=ff_total,
                    chutes_no_gol_casa_total=cgc_total, chutes_no_gol_fora_total=cgf_total,
                    escanteios_casa_total=ec_total, escanteios_fora_total=ef_total,
                    cartoes_amarelos_casa_total=cac_total, cartoes_amarelos_fora_total=caf_total
                )

                StatSet.objects.create(
                    game=novo_jogo, stat_type='1T',
                    data={
                        "gols": {"Casa": str(pc1), "Fora": str(pf1)},
                        "Finalizações": {"Casa": fc1, "Fora": ff1},
                        "Chutes no Gol": {"Casa": cgc1, "Fora": cgf1},
                        "Escanteios": {"Casa": ec1, "Fora": ef1},
                        "Cartões Amarelos": {"Casa": cac1, "Fora": caf1}
                    }
                )
                StatSet.objects.create(
                    game=novo_jogo, stat_type='FT',
                    data={
                        "gols": {"Casa": str(pc_total), "Fora": str(pf_total)},
                        "Finalizações": {"Casa": fc2, "Fora": ff2},
                    }
                )

                atualizar_estatisticas_do_jogo(novo_jogo)
                
                sucessos += 1
                print(f"   [SUCESSO] Jogo salvo e estatísticas atualizadas ID {novo_jogo.id}")

            except Exception as e:
                erros += 1
                print(f"   [ERRO] Falha ao salvar jogo {index}: {e}")
        
        if sucessos > 0: messages.success(request, f"{sucessos} jogos cadastrados e analisados!")
        if erros > 0: messages.warning(request, f"{erros} jogos falharam.")
        
        return redirect('app_analise:scanner-buscar')

    return redirect('app_analise:scanner-buscar')

# -------------------------------------------------------------------------
#                                 API ENDPOINTS
# -------------------------------------------------------------------------

def carregar_times(request):
    liga_id = request.GET.get('liga_id')
    times = Time.objects.filter(liga_id=liga_id).order_by('nome')
    return JsonResponse(list(times.values('id', 'nome')), safe=False)

def listar_ligas_api(request):
    try:
        ligas = Liga.objects.all().order_by('nome').values('id', 'nome')
        return JsonResponse(list(ligas), safe=False)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

def gerar_destaques_da_liga_api(request):
    liga_id = request.GET.get('liga_id')
    if not liga_id:
        return JsonResponse({'error': "O parâmetro 'liga_id' é obrigatório."}, status=400)

    rankings_de_interesse = [
        {'titulo': 'Mais Gols (1ºT em Casa)', 'campo_db': 'placar_casa_1t', 'local': 'casa'},
        {'titulo': 'Mais Gols (2ºT em Casa)', 'campo_db': 'placar_casa_2t', 'local': 'casa'},
        {'titulo': 'Mais Gols (Total em Casa)', 'campo_db': 'placar_casa_total', 'local': 'casa'},
        {'titulo': 'Mais Gols (1ºT Fora)', 'campo_db': 'placar_fora_1t', 'local': 'fora'},
        {'titulo': 'Mais Gols (2ºT Fora)', 'campo_db': 'placar_fora_2t', 'local': 'fora'},
        {'titulo': 'Mais Gols (Total Fora)', 'campo_db': 'placar_fora_total', 'local': 'fora'},
        {'titulo': 'Defesa Mais Vazada (Total em Casa)', 'campo_db': 'placar_fora_total', 'local': 'casa'},
        {'titulo': 'Defesa Mais Vazada (Total Fora)', 'campo_db': 'placar_casa_total', 'local': 'fora'},
        {'titulo': 'Defesa Menos Vazada (Total em Casa)', 'campo_db': 'placar_fora_total', 'local': 'casa', 'order': 'asc'},
        {'titulo': 'Defesa Menos Vazada (Total Fora)', 'campo_db': 'placar_casa_total', 'local': 'fora', 'order': 'asc'},
        {'titulo': 'Mais Finalizações (1ºT em Casa)', 'campo_db': 'finalizacao_casa_1t', 'local': 'casa'},
        {'titulo': 'Mais Finalizações (Total em Casa)', 'campo_db': 'finalizacao_casa_total', 'local': 'casa'},
        {'titulo': 'Mais Finalizações (1ºT Fora)', 'campo_db': 'finalizacao_fora_1t', 'local': 'fora'},
        {'titulo': 'Mais Finalizações (Total Fora)', 'campo_db': 'finalizacao_fora_total', 'local': 'fora'},
        {'titulo': 'Menos Finalizações (Total em Casa)', 'campo_db': 'finalizacao_casa_total', 'local': 'casa', 'order': 'asc'},
        {'titulo': 'Menos Finalizações (Total Fora)', 'campo_db': 'finalizacao_fora_total', 'local': 'fora', 'order': 'asc'},
        {'titulo': 'Mais Chutes no Gol (1ºT em Casa)', 'campo_db': 'chutes_no_gol_casa_1t', 'local': 'casa'},
        {'titulo': 'Mais Chutes no Gol (Total em Casa)', 'campo_db': 'chutes_no_gol_casa_total', 'local': 'casa'},
        {'titulo': 'Mais Chutes no Gol (1ºT Fora)', 'campo_db': 'chutes_no_gol_fora_1t', 'local': 'fora'},
        {'titulo': 'Mais Chutes no Gol (Total Fora)', 'campo_db': 'chutes_no_gol_fora_total', 'local': 'fora'},
        {'titulo': 'Menos Chutes no Gol (Total em Casa)', 'campo_db': 'chutes_no_gol_casa_total', 'local': 'casa', 'order': 'asc'},
        {'titulo': 'Menos Chutes no Gol (Total Fora)', 'campo_db': 'chutes_no_gol_fora_total', 'local': 'fora', 'order': 'asc'},
        {'titulo': 'Mais Escanteios (1ºT em Casa)', 'campo_db': 'escanteios_casa_1t', 'local': 'casa'},
        {'titulo': 'Mais Escanteios (2ºT em Casa)', 'campo_db': 'escanteios_casa_2t', 'local': 'casa'},
        {'titulo': 'Mais Escanteios (Total em Casa)', 'campo_db': 'escanteios_casa_total', 'local': 'casa'},
        {'titulo': 'Mais Escanteios (1ºT Fora)', 'campo_db': 'escanteios_fora_1t', 'local': 'fora'},
        {'titulo': 'Mais Escanteios (2ºT Fora)', 'campo_db': 'escanteios_fora_2t', 'local': 'fora'},
        {'titulo': 'Mais Escanteios (Total Fora)', 'campo_db': 'escanteios_fora_total', 'local': 'fora'},
        {'titulo': 'Menos Escanteios (Total em Casa)', 'campo_db': 'escanteios_casa_total', 'local': 'casa', 'order': 'asc'},
        {'titulo': 'Menos Escanteios (Total Fora)', 'campo_db': 'escanteios_fora_total', 'local': 'fora', 'order': 'asc'},
        {'titulo': 'Mais Cartões (1ºT em Casa)', 'campo_db': 'cartoes_amarelos_casa_1t', 'local': 'casa'},
        {'titulo': 'Mais Cartões (Total em Casa)', 'campo_db': 'cartoes_amarelos_casa_total', 'local': 'casa'},
        {'titulo': 'Mais Cartões (1ºT Fora)', 'campo_db': 'cartoes_amarelos_fora_1t', 'local': 'fora'},
        {'titulo': 'Mais Cartões (Total Fora)', 'campo_db': 'cartoes_amarelos_fora_total', 'local': 'fora'},
        {'titulo': 'Menos Cartões (Total em Casa)', 'campo_db': 'cartoes_amarelos_casa_total', 'local': 'casa', 'order': 'asc'},
        {'titulo': 'Menos Cartões (Total Fora)', 'campo_db': 'cartoes_amarelos_fora_total', 'local': 'fora', 'order': 'asc'},
    ]

    destaques_encontrados = []

    for ranking in rankings_de_interesse:
        try:
            campo_time_id = 'time_casa_id' if ranking['local'] == 'casa' else 'time_fora_id'
            campo_time_nome = 'time_casa__nome' if ranking['local'] == 'casa' else 'time_fora__nome'

            order = ranking.get('order', 'desc')
            order_by_clause = 'media' if order == 'asc' else '-media'

            lider_query = Jogo.objects.filter(
                liga_id=liga_id
            ).values(
                campo_time_id,
                campo_time_nome
            ).annotate(
                media=Avg(ranking['campo_db'])
            ).filter(media__isnull=False).order_by(order_by_clause)

            lider = lider_query.first()

            if lider:
                destaques_encontrados.append({
                    "titulo": ranking['titulo'],
                    "time_nome": lider[campo_time_nome],
                    "media_estatistica": round(lider['media'], 2),
                    "ordem": order
                })
        except Exception as e:
            print(f"Erro ao calcular ranking '{ranking['titulo']}': {e}")
            continue
    destaques_encontrados.sort(key=lambda x: x['ordem'] == 'asc')
    return JsonResponse(destaques_encontrados, safe=False)

def get_times_for_liga(request):
    liga_id = request.GET.get('liga_id')
    times = Time.objects.filter(liga_id=liga_id).order_by('nome')
    return JsonResponse(list(times.values('id', 'nome')), safe=False)

def get_times_for_add_jogo(request, liga_id):
    times = Time.objects.filter(liga_id=liga_id).order_by('nome')
    return JsonResponse({"times": list(times.values('id', 'nome'))})

def ver_jogos_liga(request, liga_id):
    liga = get_object_or_404(Liga, id=liga_id)
    jogos_da_liga = Jogo.objects.filter(liga=liga).order_by('-data', '-rodada')
    contexto = {
        'liga': liga,
        'jogos_da_liga': jogos_da_liga
    }
    return render(request, 'app_analise/ver_jogos_liga.html', contexto)

def comparar_times_api(request):
    time_a_id = request.GET.get('time_a')
    time_b_id = request.GET.get('time_b')

    stats_a = get_object_or_404(AnaliseTime, time_id=time_a_id)
    stats_b = get_object_or_404(AnaliseTime, time_id=time_b_id)

    data = {
        'labels': ['Média Gols Marcados', 'Média Gols Sofridos', 'Média Finalizações', 'Média Escanteios'],
        'time_a': {
            'nome': stats_a.time.nome,
            'stats': [
                stats_a.media_placar_geral_total,
                stats_b.media_placar_geral_total, 
                stats_a.media_finalizacao_geral_total,
                stats_a.media_escanteios_geral_total,
            ]
        },
        'time_b': {
            'nome': stats_b.time.nome,
            'stats': [
                stats_b.media_placar_geral_total,
                stats_a.media_placar_geral_total, 
                stats_b.media_finalizacao_geral_total,
                stats_b.media_escanteios_geral_total,
            ]
        }
    }
    return JsonResponse(data)

def get_team_stats(request, time_id):
    stats = get_object_or_404(AnaliseTime, time_id=time_id)
    data = {
        'nome': stats.time.nome,
        'media_gols_total': stats.media_placar_geral_total,
        'media_finalizacoes_total': stats.media_finalizacao_geral_total,
        'media_chutes_no_gol_total': stats.media_chutes_no_gol_geral_total,
        'media_escanteios_total': stats.media_escanteios_geral_total,
    }
    return JsonResponse(data)

def get_custom_stats_api(request, time_a_id, time_b_id):
    try:
        analise_a = AnaliseTime.objects.get(time_id=time_a_id)
        analise_b = AnaliseTime.objects.get(time_id=time_b_id)
        
        medias_sofridas_a = calcular_medias_sofridas(analise_a, 'casa')
        medias_sofridas_b = calcular_medias_sofridas(analise_b, 'fora')

        stats_data = {
            'time_a': {
                'gols_marcados_1t': analise_a.media_placar_casa_1t, 'gols_marcados_2t': analise_a.media_placar_casa_2t, 'gols_marcados_total': analise_a.media_placar_casa_total,
                'gols_sofridos_1t': medias_sofridas_a.get('gols_1t', 0), 'gols_sofridos_2t': medias_sofridas_a.get('gols_2t', 0), 'gols_sofridos_total': medias_sofridas_a.get('gols_total', 0),
                'finalizacoes_marcados_1t': analise_a.media_finalizacao_casa_1t, 'finalizacoes_marcados_2t': analise_a.media_finalizacao_casa_2t, 'finalizacoes_marcados_total': analise_a.media_finalizacao_casa_total,
                'finalizacoes_sofridos_1t': medias_sofridas_a.get('finalizacoes_1t', 0), 'finalizacoes_sofridos_2t': medias_sofridas_a.get('finalizacoes_2t', 0), 'finalizacoes_sofridos_total': medias_sofridas_a.get('finalizacoes_total', 0),
                'chutes_marcados_1t': analise_a.media_chutes_no_gol_casa_1t, 'chutes_marcados_2t': analise_a.media_chutes_no_gol_casa_2t, 'chutes_marcados_total': analise_a.media_chutes_no_gol_casa_total,
                'chutes_sofridos_1t': medias_sofridas_a.get('chutes_1t', 0), 'chutes_sofridos_2t': medias_sofridas_a.get('chutes_2t', 0), 'chutes_sofridos_total': medias_sofridas_a.get('chutes_total', 0),
                'escanteios_marcados_1t': analise_a.media_escanteios_casa_1t, 'escanteios_marcados_2t': analise_a.media_escanteios_casa_2t, 'escanteios_marcados_total': analise_a.media_escanteios_casa_total,
                'escanteios_sofridos_1t': medias_sofridas_a.get('escanteios_1t', 0), 'escanteios_sofridos_2t': medias_sofridas_a.get('escanteios_2t', 0), 'escanteios_sofridos_total': medias_sofridas_a.get('escanteios_total', 0),
                'cartoes_marcados_1t': analise_a.media_cartoes_amarelos_casa_1t, 'cartoes_marcados_2t': analise_a.media_cartoes_amarelos_casa_2t, 'cartoes_marcados_total': analise_a.media_cartoes_amarelos_casa_total,
            },
            'time_b': {
                'gols_marcados_1t': analise_b.media_placar_fora_1t, 'gols_marcados_2t': analise_b.media_placar_fora_2t, 'gols_marcados_total': analise_b.media_placar_fora_total,
                'gols_sofridos_1t': medias_sofridas_b.get('gols_1t', 0), 'gols_sofridos_2t': medias_sofridas_b.get('gols_2t', 0), 'gols_sofridos_total': medias_sofridas_b.get('gols_total', 0),
                'finalizacoes_marcados_1t': analise_b.media_finalizacao_fora_1t, 'finalizacoes_marcados_2t': analise_b.media_finalizacao_fora_2t, 'finalizacoes_marcados_total': analise_b.media_finalizacao_fora_total,
                'finalizacoes_sofridos_1t': medias_sofridas_b.get('finalizacoes_1t', 0), 'finalizacoes_sofridos_2t': medias_sofridas_b.get('finalizacoes_2t', 0), 'finalizacoes_sofridos_total': medias_sofridas_b.get('finalizacoes_total', 0),
                'chutes_marcados_1t': analise_b.media_chutes_no_gol_fora_1t, 'chutes_marcados_2t': analise_b.media_chutes_no_gol_fora_2t, 'chutes_marcados_total': analise_b.media_chutes_no_gol_fora_total,
                'chutes_sofridos_1t': medias_sofridas_b.get('chutes_1t', 0), 'chutes_sofridos_2t': medias_sofridas_b.get('chutes_2t', 0), 'chutes_sofridos_total': medias_sofridas_b.get('chutes_total', 0),
                'escanteios_marcados_1t': analise_b.media_escanteios_fora_1t, 'escanteios_marcados_2t': analise_b.media_escanteios_fora_2t, 'escanteios_marcados_total': analise_b.media_escanteios_fora_total,
                'escanteios_sofridos_1t': medias_sofridas_b.get('escanteios_1t', 0), 'escanteios_sofridos_2t': medias_sofridas_b.get('escanteios_2t', 0), 'escanteios_sofridos_total': medias_sofridas_b.get('escanteios_total', 0),
                'cartoes_marcados_1t': analise_b.media_cartoes_amarelos_fora_1t, 'cartoes_marcados_2t': analise_b.media_cartoes_amarelos_fora_2t, 'cartoes_marcados_total': analise_b.media_cartoes_amarelos_fora_total,
        }
        }
        return JsonResponse(stats_data)
        
    except AnaliseTime.DoesNotExist:
        return JsonResponse({'erro': 'Time não encontrado'}, status=404)

@login_required
def api_tendencia_analisador(request):
    time_casa_id = request.GET.get('time_casa_id')
    time_fora_id = request.GET.get('time_fora_id')

    if not time_casa_id or not time_fora_id:
        return JsonResponse({'error': 'IDs de time faltando'}, status=400)

    try:
        time_casa = Time.objects.get(id=time_casa_id)
        time_fora = Time.objects.get(id=time_fora_id)

        stats_casa = _get_individual_team_stats(time_casa, 'casa')
        stats_fora = _get_individual_team_stats(time_fora, 'fora')
        
        def calc_avg(val1, val2):
            return f"{(Decimal(val1) + Decimal(val2)) / 2:.2f}"

        resposta = {
            'time_casa_nome': time_casa.nome,
            'time_fora_nome': time_fora.nome,
            'total_jogos_casa': stats_casa['total_jogos'],
            'total_jogos_fora': stats_fora['total_jogos'],
            'stats_1t': {},
            'stats_2t': {}
        }

        mercados = ['chutes_no_gol', 'finalizacoes', 'escanteios', 'cartoes']
        linhas = {
            'chutes_no_gol': ['o05', 'o15', 'o25'],
            'finalizacoes': ['o35', 'o45', 'o55'],
            'escanteios': ['o05', 'o15', 'o25'],
            'cartoes': ['o05', 'o15', 'o25']
        }

        for market in mercados:
            resposta['stats_1t'][market] = {}
            resposta['stats_2t'][market] = {}
            for line in linhas[market]:
                casa_1t = stats_casa['stats_1t'][market][line]
                fora_1t = stats_fora['stats_1t'][market][line]
                resposta['stats_1t'][market][line] = {
                    'casa': f"{casa_1t:.2f}",
                    'fora': f"{fora_1t:.2f}",
                    'avg': calc_avg(casa_1t, fora_1t)
                }
                casa_2t = stats_casa['stats_2t'][market][line]
                fora_2t = stats_fora['stats_2t'][market][line]
                resposta['stats_2t'][market][line] = {
                    'casa': f"{casa_2t:.2f}",
                    'fora': f"{fora_2t:.2f}",
                    'avg': calc_avg(casa_2t, fora_2t)
                }

        return JsonResponse(resposta)

    except Time.DoesNotExist:
        return JsonResponse({'error': 'Time não encontrado'}, status=404)
    except Exception as e:
        print(f"ERRO NA API api_tendencia_analisador: {e}") 
        return JsonResponse({'error': str(e)}, status=500)

def api_calcular_btts_ponderado(request):
    time_a_id = request.GET.get('time_a')
    time_b_id = request.GET.get('time_b')

    if not time_a_id or not time_b_id:
        return JsonResponse({'error': 'IDs dos times são obrigatórios'}, status=400)

    try:
        time_casa = Time.objects.get(id=time_a_id)
        time_visitante = Time.objects.get(id=time_b_id)
    except Time.DoesNotExist:
        return JsonResponse({'error': 'Um dos times não foi encontrado'}, status=404)

    metricas_casa = calcular_metricas_btts(time_casa, 'casa')
    metricas_visitante = calcular_metricas_btts(time_visitante, 'fora')

    probabilidade_final = (metricas_casa['pct_marcando'] * 0.35) + \
                          (metricas_visitante['pct_marcando'] * 0.35) + \
                          (metricas_casa['pct_sofrendo'] * 0.15) + \
                          (metricas_visitante['pct_sofrendo'] * 0.15)
    
    probabilidade_final = min(probabilidade_final, 99.0)

    return JsonResponse({
        'probabilidade_btts': round(probabilidade_final),
        'metricas_casa': metricas_casa,
        'metricas_visitante': metricas_visitante,
    })

def calcular_classificacao_liga(request, liga_id):
    try:
        liga = Liga.objects.get(id=liga_id)
        times = Time.objects.filter(liga=liga)
        
        dados_classificacao = []

        for time in times:
            jogos = Jogo.objects.filter(Q(time_casa=time) | Q(time_fora=time))

            pontos = 0
            jogos_disputados = 0
            gols_pro = 0
            gols_contra = 0

            for jogo in jogos:
                jogos_disputados += 1

                gols_casa_partida = jogo.placar_casa_total
                gols_fora_partida = jogo.placar_fora_total

                if jogo.time_casa == time:
                    gols_pro += gols_casa_partida
                    gols_contra += gols_fora_partida
                    if gols_casa_partida > gols_fora_partida:
                        pontos += 3
                    elif gols_casa_partida == gols_fora_partida:
                        pontos += 1
                else: 
                    gols_pro += gols_fora_partida
                    gols_contra += gols_casa_partida
                    if gols_fora_partida > gols_casa_partida:
                        pontos += 3
                    elif gols_fora_partida == gols_casa_partida:
                        pontos += 1
            
            combinado_gols = gols_pro + gols_contra

            dados_classificacao.append({
                'time_id': time.id,
                'time_nome': time.nome,
                'P': pontos,
                'J': jogos_disputados,
                'GP': gols_pro,
                'GC': gols_contra,
                'combinado_gols': combinado_gols
            })

        dados_classificacao.sort(key=lambda x: x['P'], reverse=True)
        
        return JsonResponse({'classificacao': dados_classificacao})

    except Liga.DoesNotExist:
        return JsonResponse({'error': 'Liga não encontrada'}, status=404)

def api_calcular_over15_ponderado(request):
    time_a_id = request.GET.get('time_a')
    time_b_id = request.GET.get('time_b')
    if not time_a_id or not time_b_id: return JsonResponse({'error': 'IDs dos times são obrigatórios'}, status=400)
    try:
        time_casa = Time.objects.get(id=time_a_id)
        time_visitante = Time.objects.get(id=time_b_id)
    except Time.DoesNotExist: return JsonResponse({'error': 'Um dos times não foi encontrado'}, status=404)

    metricas_casa = calcular_metricas_over15(time_casa)
    metricas_visitante = calcular_metricas_over15(time_visitante)
    
    prob_final = (metricas_casa['pct_over15_casa'] * 0.5) + (metricas_visitante['pct_over15_fora'] * 0.5)
    
    return JsonResponse({
        'probabilidade_over15': round(prob_final),
        'metricas_casa': metricas_casa,
        'metricas_visitante': metricas_visitante,
    })

# -------------------------------------------------------------------------
#                                 SCANNER & DATA ENTRY
# -------------------------------------------------------------------------

@login_required
def scanner_buscar_view(request):
    contexto = {
        'logs': [],
        'jogos_encontrados': [],
        'todas_as_ligas': Liga.objects.all(),
        'liga_slug_value': '',
        'data_raspagem_value': '',
    }

    liga_slug = request.POST.get('liga_slug') or request.GET.get('liga_slug')
    data_input = request.POST.get('data_raspagem') or request.GET.get('data_raspagem')

    contexto['liga_slug_value'] = liga_slug
    contexto['data_raspagem_value'] = data_input

    if liga_slug and data_input:
        try:
            game_ids, logs_busca = buscar_jogos_espn(liga_slug, data_input)
            contexto['logs'].extend(logs_busca)
            
            if game_ids:
                todos_times = Time.objects.all()
                times_cache = {}
                for t in todos_times:
                    norm = normalize_name(t.nome)
                    times_cache[norm] = t

                for game_id in game_ids:
                    if Jogo.objects.filter(espn_id=game_id).exists():
                        contexto['logs'].append(f"✅ Jogo ID {game_id} já cadastrado. Pulando.")
                        continue
                        
                    dados_jogo_raspado, erro = raspar_estatisticas_jogo(game_id)
                    
                    if dados_jogo_raspado:
                        nome_casa = dados_jogo_raspado['nome_casa']
                        nome_fora = dados_jogo_raspado['nome_fora']
                        norm_casa = normalize_name(nome_casa)
                        norm_fora = normalize_name(nome_fora)
                        
                        time_casa_id = None
                        time_fora_id = None
                        liga_id = None

                        if norm_casa in times_cache:
                            time_casa_id = times_cache[norm_casa].id
                            if times_cache[norm_casa].liga:
                                liga_id = times_cache[norm_casa].liga.id
                        
                        if norm_fora in times_cache:
                            time_fora_id = times_cache[norm_fora].id
                            if not liga_id and times_cache[norm_fora].liga:
                                liga_id = times_cache[norm_fora].liga.id
                        
                        dados_jogo_raspado['time_casa_id_encontrado'] = time_casa_id
                        dados_jogo_raspado['time_fora_id_encontrado'] = time_fora_id
                        dados_jogo_raspado['liga_id_encontrada'] = liga_id
                        
                        contexto['jogos_encontrados'].append(dados_jogo_raspado)
                    else:
                        contexto['logs'].append(f" {erro}")
        
        except Exception as e:
            messages.error(request, f"Ocorreu um erro geral: {e}")

    return render(request, 'app_analise/scanner_pagina.html', contexto)