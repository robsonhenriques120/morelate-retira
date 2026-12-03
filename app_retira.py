import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import io
import unicodedata

st.set_page_config(
    page_title="Morelate - Controle de Retira",
    page_icon="🏪",
    layout="wide",
    initial_sidebar_state="expanded"
)

FUSO_SP = ZoneInfo("America/Sao_Paulo")

# --- 1. SENHA DE ACESSO ---
def verificar_senha():
    if "autenticado" not in st.session_state:
        st.session_state.autenticado = False

    if not st.session_state.autenticado:
        st.markdown("### 🔒 Acesso Restrito - Retira & Balcão Morelate")
        senha_digitada = st.text_input("Digite a senha de acesso:", type="password")
        if st.button("Entrar"):
            senha_correta = st.secrets.get("senha_balcao", "morelate2026")
            if senha_digitada == senha_correta:
                st.session_state.autenticado = True
                st.rerun()
            else:
                st.error("❌ Senha incorreta.")
        st.stop()

verificar_senha()

# --- 2. IDENTIDADE VISUAL ---
st.markdown("""
    <style>
    .header-card {
        background-color: #0B6E31;
        padding: 18px 15px 14px 15px;
        border-radius: 12px;
        text-align: center;
        margin-bottom: 20px;
        box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
    }
    .header-title { color: #FFFFFF; font-size: 26px; font-weight: 700; margin: 0; }
    .header-subtitle { color: #D9F2E2; font-size: 14px; margin-top: 4px; }
    div.stButton > button:first-child {
        background-color: #0B6E31;
        color: white;
        font-size: 16px;
        font-weight: bold;
        border-radius: 10px;
        padding: 10px 20px;
        border: none;
    }
    div.stButton > button:first-child:hover { background-color: #085224; color: white; }
    </style>
""", unsafe_allow_html=True)

# --- 3. CONEXÃO GOOGLE SHEETS ---
@st.cache_resource
def conectar_planilha_retira():
    escopos = gspread.auth.DEFAULT_SCOPES
    credenciais_dict = dict(st.secrets["connections"]["gsheets"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    
    planilha = cliente.open_by_key("1I3V8UxkeQyP1tO7TZIVbQk7HQrxv-FSsz5l3ChCMsV4")
    abas_existentes = [aba.title for aba in planilha.worksheets()]
    
    if "Retira_Conferidos" not in abas_existentes:
        aba_conf = planilha.add_worksheet(title="Retira_Conferidos", rows="3000", cols="10")
        aba_conf.append_row([
            "Requisicao", "Dt_Cadastro", "Cliente", "Transportador", 
            "Valor", "Conferente", "Fim_Conferencia", "Data_Importacao"
        ])
    else:
        aba_conf = planilha.worksheet("Retira_Conferidos")
        
    if "Retira_Baixas" not in abas_existentes:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="3000", cols="6")
        aba_baixas.append_row([
            "Data_Hora_Retirada", "Requisicao", "Cliente", 
            "Retirado_Por", "Conferente_Balcao", "Observacao"
        ])
    else:
        aba_baixas = planilha.worksheet("Retira_Baixas")

    if "Retira_Cancelados" not in abas_existentes:
        aba_canc = planilha.add_worksheet(title="Retira_Cancelados", rows="3000", cols="6")
        aba_canc.append_row([
            "Data_Hora_Cancelamento", "Requisicao", "Cliente", 
            "Motivo", "Responsavel", "Observacao"
        ])
    else:
        aba_canc = planilha.worksheet("Retira_Cancelados")
        
    return aba_conf, aba_baixas, aba_canc

@st.cache_data(ttl=20)
def carregar_dados(_aba_conf, _aba_baixas, _aba_canc):
    df_c = pd.DataFrame(_aba_conf.get_all_records())
    df_b = pd.DataFrame(_aba_baixas.get_all_records())
    df_x = pd.DataFrame(_aba_canc.get_all_records())
    return df_c, df_b, df_x

def remover_acentos(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', str(texto)) if unicodedata.category(c) != 'Mn')

def converter_valor_brl(valor_str):
    try:
        limpo = str(valor_str).replace("R$", "").replace(".", "").replace(",", ".").strip()
        return float(limpo)
    except Exception:
        return 0.0

def formatar_brl(valor_float):
    return f"R$ {valor_float:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

# --- 4. LEITURA DO ARQUIVO CNS_251_01 (JACSYS) ---
def processar_csv_251(arquivo_csv):
    texto = arquivo_csv.getvalue().decode("latin1", errors="ignore")
    df = pd.read_csv(io.StringIO(texto), sep=";", dtype=str)
    df.columns = [remover_acentos(c).strip().replace('"', '') for c in df.columns]
    
    df = df.dropna(subset=["Requisicao"]).copy()
    df["Requisicao"] = df["Requisicao"].str.strip()
    df = df[df["Requisicao"].str.isdigit()]
    
    # Filtra EXCLUSIVAMENTE RETIRA e BALCAO
    df["Transp_Limpo"] = df["Transportador"].fillna("").apply(remover_acentos).str.upper().str.strip()
    df = df[df["Transp_Limpo"].str.contains("RETIRA|BALCAO", na=False)].copy()
    df = df.drop_duplicates(subset=["Requisicao"], keep="first")
    
    return pd.DataFrame({
        "Requisicao": df["Requisicao"],
        "Dt_Cadastro": df["Dt.Cadastro"].fillna("").str.strip(),
        "Cliente": df["Cliente"].fillna("").str.strip(),
        "Transportador": df["Transportador"].fillna("").str.strip(),
        "Valor": df["Total"].fillna("0,00").str.strip(),
        "Conferente": df["Conferente"].fillna("").str.strip(),
        "Fim_Conferencia": df["Fim Conf."].fillna("").str.strip()
    })

# --- 5. CÁLCULO DE SLA 24 HORAS ---
def calcular_sla_24h(df):
    agora = datetime.now(FUSO_SP)
    status_lista = []
    restante_lista = []
    minutos_restantes = []

    for _, row in df.iterrows():
        data_imp_str = str(row.get("Data_Importacao", "")).strip()
        fim_conf_str = str(row.get("Fim_Conferencia", "")).strip()
        
        try:
            dt_base = datetime.strptime(data_imp_str, "%d/%m/%Y %H:%M:%S").replace(tzinfo=FUSO_SP)
            # Se a conferência no Jacsys foi em dia anterior à importação, considera início do dia seguinte ou alerta
            if fim_conf_str:
                dt_conf_data = datetime.strptime(fim_conf_str, "%d/%m/%Y").date()
                if dt_conf_data < dt_base.date():
                    dt_base = datetime.combine(dt_conf_data, datetime.strptime("18:00:00", "%H:%M:%S").time(), tzinfo=FUSO_SP)

            limite = dt_base + timedelta(hours=24)
            diff = limite - agora
            total_mins = int(diff.total_seconds() // 60)
            minutos_restantes.append(total_mins)

            if total_mins <= 0:
                horas_passadas = abs(total_mins) // 60
                status_lista.append("🔴 VENCIDO (>24h)")
                restante_lista.append(f"Expirou há {horas_passadas}h")
            elif total_mins <= 360:  # Menos de 6 horas para vencer
                h = total_mins // 60
                m = total_mins % 60
                status_lista.append("🟡 ATENÇÃO (<6h)")
                restante_lista.append(f"Restam {h}h {m:02d}m")
            else:
                h = total_mins // 60
                m = total_mins % 60
                status_lista.append("🟢 NO PRAZO")
                restante_lista.append(f"Restam {h}h {m:02d}m")
        except Exception:
            minutos_restantes.append(99999)
            status_lista.append("⚪ Sem horário")
            restante_lista.append("-")

    df = df.copy()
    df["Status_Prazo"] = status_lista
    df["Tempo_Restante"] = restante_lista
    df["_ordem_urgencia"] = minutos_restantes
    return df.sort_values(by="_ordem_urgencia", ascending=True)

# --- 6. INTERFACE ---
st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão</p>
        <p class="header-subtitle">Painel de Pedidos Prontos • Prazo Máximo de Retirada: 24 Horas</p>
    </div>
""", unsafe_allow_html=True)

aba_conf, aba_baixas, aba_canc = conectar_planilha_retira()
df_conf, df_baixas, df_canc = carregar_dados(aba_conf, aba_baixas, aba_canc)

if not df_conf.empty:
    df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
    reqs_baixadas = set(df_baixas["Requisicao"].astype(str).str.strip()) if not df_baixas.empty else set()
    reqs_canceladas = set(df_canc["Requisicao"].astype(str).str.strip()) if not df_canc.empty else set()
    reqs_finalizadas = reqs_baixadas.union(reqs_canceladas)
    
    df_pendentes = df_conf[~df_conf["Requisicao"].isin(reqs_finalizadas)].copy()
    df_pendentes = calcular_sla_24h(df_pendentes)
else:
    df_pendentes = pd.DataFrame(columns=[
        "Requisicao", "Dt_Cadastro", "Cliente", "Transportador", 
        "Valor", "Conferente", "Fim_Conferencia", "Data_Importacao",
        "Status_Prazo", "Tempo_Restante", "_ordem_urgencia"
    ])

# --- BARRA LATERAL ---
with st.sidebar:
    st.header("📥 Alimentar Pedidos (CNS_251)")
    arquivo_csv = st.file_uploader("Selecione o CSV do Jacsys (CNS_251_01):", type=["csv"])
    
    if arquivo_csv is not None:
        if st.button("🚀 Carregar Planilha no Painel", use_container_width=True):
            try:
                df_novo = processar_csv_251(arquivo_csv)
                reqs_existentes = set(df_conf["Requisicao"].astype(str).str.strip()) if not df_conf.empty else set()
                df_inserir = df_novo[~df_novo["Requisicao"].isin(reqs_existentes)].copy()
                
                if not df_inserir.empty:
                    agora_imp = datetime.now(FUSO_SP).strftime("%d/%m/%Y %H:%M:%S")
                    df_inserir["Data_Importacao"] = agora_imp
                    aba_conf.append_rows(df_inserir.values.tolist())
                    st.success(f"✅ {len(df_inserir)} novos pedidos carregados!")
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.info("ℹ️ Todos os pedidos de Retira/Balcão desse arquivo já estão na planilha.")
            except Exception as e:
                st.error(f"Erro ao ler CSV: {e}")

    st.divider()
    st.caption("⏰ **Regra Fiscal:** Pedidos não retirados em até **24h** devem ser cobrados ou cancelados antes de expirar a janela da NF-e.")
    if st.button("🔒 Sair / Bloquear Tela", use_container_width=True):
        st.session_state.autenticado = False
        st.rerun()

# --- ABAS DA OPERAÇÃO ---
tab_painel, tab_baixa, tab_historico = st.tabs([
    "🟢 Prontos para Retirar (SLA 24h)", 
    "✅ Registrar Retirada / Cancelamento", 
    "📋 Histórico & Cancelamentos"
])

with tab_painel:
    qtd_pendentes = len(df_pendentes)
    qtd_alerta = len(df_pendentes[df_pendentes["_ordem_urgencia"] <= 360]) if not df_pendentes.empty else 0
    valor_parado = df_pendentes["Valor"].apply(converter_valor_brl).sum() if not df_pendentes.empty else 0.0

    col_m1, col_m2, col_m3, col_b = st.columns([1, 1, 1.2, 0.8])
    with col_m1:
        st.metric("📦 Aguardando Retirada", qtd_pendentes)
    with col_m2:
        st.metric("🚨 Urgentes (<6h ou +24h)", qtd_alerta)
    with col_m3:
        st.metric("💰 Valor Parado no Balcão", formatar_brl(valor_parado))
    with col_b:
        st.write("")
        if st.button("🔄 Atualizar Tela", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    if qtd_alerta > 0:
        st.warning(f"⚠️ Atenção: Existem **{qtd_alerta} pedido(s)** próximos de estourar ou com mais de 24h! Entre em contato com o cliente ou acione o faturamento.")

    col_f1, col_f2 = st.columns([2, 1])
    with col_f1:
        busca = st.text_input("🔍 Buscar por Número da Requisição ou Nome do Cliente:")
    with col_f2:
        filtro_prazo = st.selectbox("Filtrar por Urgência:", ["Todos", "Somente Urgentes (🟡/🔴)", "Somente Vencidos (🔴)"])

    df_exibir = df_pendentes.copy()
    if busca and not df_exibir.empty:
        df_exibir = df_exibir[
            df_exibir["Requisicao"].str.contains(busca, case=False, na=False) |
            df_exibir["Cliente"].str.contains(busca, case=False, na=False)
        ]
    if filtro_prazo == "Somente Urgentes (🟡/🔴)":
        df_exibir = df_exibir[df_exibir["_ordem_urgencia"] <= 360]
    elif filtro_prazo == "Somente Vencidos (🔴)":
        df_exibir = df_exibir[df_exibir["_ordem_urgencia"] <= 0]
    
    st.dataframe(
        df_exibir[[
            "Status_Prazo", "Tempo_Restante", "Requisicao", "Cliente", 
            "Transportador", "Valor", "Fim_Conferencia", "Data_Importacao"
        ]],
        use_container_width=True,
        hide_index=True
    )

with tab_baixa:
    if "enviando_retira" not in st.session_state:
        st.session_state.enviando_retira = False

    tipo_operacao = st.radio(
        "Selecione o tipo de baixa:",
        ["✅ Registrar Retirada pelo Cliente", "🚫 Registrar Cancelamento / Devolução (Antes de 24h)"],
        horizontal=True
    )

    if not df_pendentes.empty:
        opcoes_req = ["Selecione o pedido..."] + [
            f"{row['Requisicao']} | {row['Cliente']} ({row['Status_Prazo']} - R$ {row['Valor']})"
            for _, row in df_pendentes.iterrows()
        ]
        escolha = st.selectbox("Pedido Pendente (ordenado por urgência):", opcoes_req)

        if escolha != "Selecione o pedido...":
            req_final = escolha.split(" | ")[0].strip()
            dados_req = df_pendentes[df_pendentes["Requisicao"] == req_final].iloc[0]
            cliente_final = dados_req["Cliente"]

            st.info(f"**Cliente:** {cliente_final} | **Valor:** R$ {dados_req['Valor']} | **Prazo:** {dados_req['Status_Prazo']} ({dados_req['Tempo_Restante']})")

            if tipo_operacao.startswith("✅"):
                col1, col2 = st.columns(2)
                with col1:
                    retirado_por = st.text_input("Nome de quem retirou (Cliente / Motorista):")
                with col2:
                    conferente_balcao = st.text_input("Conferente do Balcão (Quem entregou):")
                obs_retira = st.text_input("Observação (opcional - ex: Placa, RG, volume):")

                if st.button("💾 Confirmar Retirada", disabled=st.session_state.enviando_retira):
                    if not req_final or not retirado_por.strip() or not conferente_balcao.strip():
                        st.error("❌ Preencha a Requisição, quem retirou e o nome do conferente.")
                    else:
                        st.session_state.enviando_retira = True
                        try:
                            with st.spinner("Registrando retirada..."):
                                todas_baixas = aba_baixas.get_all_records()
                                reqs_ja_baixadas = [str(linha.get("Requisicao", "")).strip() for linha in todas_baixas]
                                if req_final in reqs_ja_baixadas:
                                    st.warning(f"⚠️ A Requisição {req_final} já foi baixada anteriormente!")
                                else:
                                    agora = datetime.now(FUSO_SP).strftime("%d/%m/%Y %H:%M:%S")
                                    aba_baixas.append_row([
                                        agora, req_final, cliente_final, 
                                        retirado_por.strip(), conferente_balcao.strip(), obs_retira.strip()
                                    ])
                                    st.success(f"✅ Retirada da Requisição {req_final} registrada com sucesso!")
                                    st.cache_data.clear()
                                    st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao salvar no Google Sheets: {e}")
                        finally:
                            st.session_state.enviando_retira = False
            else:
                col1, col2 = st.columns(2)
                with col1:
                    motivo_canc = st.selectbox("Motivo do Cancelamento:", [
                        "Prazo de 24h expirado / Não retirado",
                        "Cliente desistiu da compra",
                        "Erro de digitação / Pedido duplicado",
                        "Falta de estoque / Avaria",
                        "Outro"
                    ])
                with col2:
                    resp_canc = st.text_input("Responsável pelo registro:")
                obs_canc = st.text_input("Observação (ex: Protocolo de cancelamento da NF-e):")

                if st.button("🚫 Confirmar Cancelamento", disabled=st.session_state.enviando_retira):
                    if not resp_canc.strip():
                        st.error("❌ Informe o nome do responsável pelo registro.")
                    else:
                        st.session_state.enviando_retira = True
                        try:
                            with st.spinner("Registrando cancelamento..."):
                                agora = datetime.now(FUSO_SP).strftime("%d/%m/%Y %H:%M:%S")
                                aba_canc.append_row([
                                    agora, req_final, cliente_final,
                                    motivo_canc, resp_canc.strip(), obs_canc.strip()
                                ])
                                st.success(f"🚫 Pedido {req_final} movido para Cancelados.")
                                st.cache_data.clear()
                                st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao salvar cancelamento: {e}")
                        finally:
                            st.session_state.enviando_retira = False
    else:
        st.success("🎉 Nenhum pedido pendente no balcão no momento!")

with tab_historico:
    sub_ret, sub_canc = st.tabs(["✅ Retiradas Concluídas", "🚫 Pedidos Cancelados"])
    
    with sub_ret:
        if not df_baixas.empty:
            st.dataframe(df_baixas.iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("Nenhuma retirada registrada ainda.")
            
    with sub_canc:
        if not df_canc.empty:
            st.dataframe(df_canc.iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum cancelamento registrado.")
