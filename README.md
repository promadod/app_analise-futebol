# ⚽ Sistema de Análise Esportiva & Gestão de Bancas (Django)

> Uma plataforma Full-Stack robusta para análise estatística de futebol, previsão de probabilidades (Odds Reais) e gestão profissional de bancas de apostas esportivas.

![Python](https://img.shields.io/badge/Backend-Django_5.x-green)
![Data Science](https://img.shields.io/badge/Data-Pandas-blue)
![Scraping](https://img.shields.io/badge/Scraping-Playwright_&_BS4-orange)
![Status](https://img.shields.io/badge/Status-Em_Desenvolvimento-yellow)

## 📖 Sobre o Projeto

Este sistema resolve dois problemas principais do apostador profissional: **acesso a dados confiáveis** e **gestão financeira**. 

Através de um **Scanner Automatizado**, o sistema coleta dados de jogos (ESPN) em tempo real ou retroativamente, processa estatísticas avançadas (HT/FT, Cantos, Cartões, xG simplificado) e compara com as linhas de mercado para encontrar valor (+EV). Além disso, oferece um Dashboard completo para controle de múltiplas bancas.

---

## 🚀 Funcionalidades Principais

### 🔍 Scanner & Data Mining
* **Web Scraping Híbrido:** Utiliza **Playwright** para renderização de páginas dinâmicas (JS) e busca de IDs de jogos, combinado com **BeautifulSoup/Requests** para extração rápida de estatísticas textuais (minuto a minuto).
* **Auto-Correction (V13 Logic):** Sistema inteligente de contingência que compara o placar final real com os eventos raspados para corrigir falhas de dados automaticamente.
* **Normalização de Nomes:** Algoritmo (`unidecode`) para unificar nomes de times (ex: "Atlético-MG" = "atleticomg") evitando duplicidade no banco.

### 📊 Análise Estatística (Moneyball)
* **Probabilidades Calculadas:** Algoritmos que geram probabilidades para mercados de:
    * Gols (Over/Under 0.5, 1.5, 2.5)
    * BTTS (Ambas Marcam) - Com cálculo ponderado (Casa/Fora).
    * Escanteios, Cartões e Finalizações.
* **Explorador de Dados:** Ferramenta para filtrar jogos passados baseados em condições específicas (ex: "Mostrar jogos onde o Time A teve +15 chutes no 1º tempo").
* **Comparador H2H:** Visualização lado a lado das médias dos times.

### 💰 Gestão de Banca (Dashboard)
* **Controle Multi-Banca:** Gerencie diferentes estratégias em bancas separadas.
* **KPIs em Tempo Real:** ROI, Taxa de Acerto (Win Rate), Odd Média e Crescimento da Banca.
* **Gráficos de Evolução:** Acompanhamento visual do lucro/prejuízo diário e mensal.

---

## 🛠️ Tecnologias Utilizadas

### Backend & Core
* **Python 3.10+**
* **Django Framework:** Estrutura MVC, ORM e Gestão de Rotas.
* **Pandas:** Manipulação de dataframes para cálculos estatísticos complexos.
* **Nest Asyncio:** Gerenciamento de loops de eventos para o Playwright dentro do Django.

### Web Scraping & Automação
* **Playwright:** Simulação de browser para acessar agendas e conteúdos dinâmicos da ESPN.
* **BeautifulSoup4:** Parsing de HTML para extração de eventos de texto.
* **Regex (re):** Extração precisa de minutos, autores de gols e estatísticas em strings não estruturadas.

### Frontend
* **Django Templates:** Renderização server-side.
* **Chart.js (Implícito):** Renderização dos gráficos de pizza e evolução da banca via JSON injetado.
* **Bootstrap:** Estilização responsiva.

---

## 📸 Screenshots

*(Espaço reservado para as imagens do sistema)*

| Dashboard de Apostas | Scanner de Jogos | Comparador de Times |
|:---:|:---:|:---:|
| ![Dashboard](screenshots/dashboard.jpeg) | ![Scanner](screenshots/scanner.jpeg) | ![Comparador](screenshots/login.jpeg) |

---

🧠 Destaque de Código: A Lógica de Raspagem

O sistema utiliza uma abordagem de Contingência de Placar (V13). Ao raspar o "minuto a minuto" de um jogo, falhas de texto podem ocorrer. O algoritmo verifica o placar final oficial no cabeçalho do site e, se houver divergência com a soma dos eventos capturados, ele "injeta" estatísticas faltantes para garantir a integridade matemática da análise.

# Exemplo simplificado da lógica de contingência
if gols_faltantes_casa_1t > 0:
    print(f"[ALERTA] Corrigindo {gols_faltantes_casa_1t} Gols perdidos.")
    stats_1T['placar_casa_1t'] = gols_reais_casa_1t
    # Ajusta chutes e finalizações proporcionalmente