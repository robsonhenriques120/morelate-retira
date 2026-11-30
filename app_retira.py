
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(
    page_title="Morelate - Controle de Retira",
    page_icon="🏪",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- TRAVA DE SENHA ---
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

# --- IDENTIDADE VISUAL ---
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

# --- CONEXÃO GOOGLE SHEETS ---
@st.cache_resource
def conectar_planilha_retira():
    escopos = gspread.auth.DEFAULT_SCOPES
    credenciais_dict = dict(st.secrets["connections"]["gsheets"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    
    planilha = cliente.open_by_key("1I3V8UxkeQyP1tO7TZIVbQk7HQrxv-FSsz5l3ChCMsV4")
    abas_existentes = [aba.title for aba in planilha.worksheets()]
    
    if "Retira_Conferidos" not in abas_existentes:
        aba_conf = planilha.add_worksheet(title="Retira_Conferidos", rows="2000", cols="10")
        aba_conf.append_row([
            "Requisicao", "Dt_Cadastro", "Cliente", "Transportador", 
            "Valor", "Conferente", "Fim_Conferencia", "Data_Importacao"
        ])
    else:
        aba_conf = planilha.worksheet("Retira_Conferidos")
        
    if "Retira_Baixas" not in abas_existentes:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="2000", cols="6")
        aba_baixas.append_row([
            "Data_Hora_Retirada", "Requisicao", "Cliente", 
            "Retirado_Por", "Conferente_Balcao", "Observacao"
        ])
    else:
        aba_baixas = planilha.worksheet("Retira_Baixas")
        
    return aba_conf, aba_baixas

@st.cache_data(ttl=20)
def carregar_dados(_aba_conf, _aba_baixas):
    df_c = pd.DataFrame(_aba_conf.get_all_records())
    df_b = pd.DataFrame(_aba_baixas.get_all_records())
    return df_c, df_b

def processar_csv_jacsys(arquivo_csv):
    # Detecta automaticamente se o CSV usa ';' ou ',' e limpa espaços nos nomes das colunas
    df = pd.read_csv(arquivo_csv, sep=None, engine="python", encoding="latin1", dtype=str)
    df.columns = df.columns.str.strip().str.replace('"', '')
    
    # Procura a coluna de Requisição mesmo se vier sem acento (Requisicao ou Requisição)
    col_req = next((c for c in df.columns if "requisi" in c.lower()), None)
    if not col_req:
        raise ValueError(f"Coluna Requisição não encontrada. Colunas no arquivo: {list(df.columns)}")

    df = df.dropna(subset=[col_req]).copy()
    df[col_req] = df[col_req].str.strip()
    df = df[df[col_req].str.isdigit()]
    
    df["Transportador"] = df["Transportador"].fillna("").str.strip()
    df = df[df["Transportador"].str.contains("RETIRA|BALCAO", case=False, na=False)]
    df = df.drop_duplicates(subset=[col_req], keep="first")
    
    return pd.DataFrame({
        "Requisicao": df[col_req],
        "Dt_Cadastro": df.get("Dt.Cadastro", pd.Series("", index=df.index)).fillna("").str.strip(),
        "Cliente": df.get("Cliente", pd.Series("", index=df.index)).fillna("").str.strip(),
        "Transportador": df["Transportador"],
        "Valor": df.get("Vlr.Total", pd.Series("0,00", index=df.index)).fillna("0,00").str.strip(),
        "Conferente": df.get("Conferente", pd.Series("", index=df.index)).fillna("").str.strip(),
        "Fim_Conferencia": df.get("Fim Conf.", pd.Series("", index=df.index)).fillna("").str.strip()
    })

# --- CABEÇALHO ---
st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão</p>
        <p class="header-subtitle">Painel de Pedidos Prontos e Comprovante de Retirada</p>
    </div>
""", unsafe_allow_html=True)

aba_conf, aba_baixas = conectar_planilha_retira()
df_conf, df_baixas = carregar_dados(aba_conf, aba_baixas)

if not df_conf.empty:
    df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
    reqs_baixadas = set(df_baixas["Requisicao"].astype(str).str.strip()) if not df_baixas.empty else set()
    df_pendentes = df_conf[~df_conf["Requisicao"].isin(reqs_baixadas)].copy()
else:
    df_pendentes = pd.DataFrame()

# --- BARRA LATERAL (UPLOAD JACSYS) ---
with st.sidebar:
    st.header("📥 Alimentar Pedidos (Jacsys)")
    arquivo_csv = st.file_uploader("Selecione o CSV (cns_251_01):", type=["csv"])
    
    if arquivo_csv is not None:
        if st.button("🚀 Carregar Planilha no Painel", use_container_width=True):
            try:
                df_novo = processar_csv_jacsys(arquivo_csv)
                reqs_existentes = set(df_conf["Requisicao"].astype(str).str.strip()) if not df_conf.empty else set()
                df_inserir = df_novo[~df_novo["Requisicao"].isin(reqs_existentes)].copy()
                
                if not df_inserir.empty:
                    agora_imp = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")
                    df_inserir["Data_Importacao"] = agora_imp
                    aba_conf.append_rows(df_inserir.values.tolist())
                    st.success(f"✅ {len(df_inserir)} novos pedidos carregados!")
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.warning("⚠️ Todos os pedidos desse arquivo já foram importados.")
            except Exception as e:
                st.error(f"Erro ao ler CSV: {e}")

    st.divider()
    if st.button("🔒 Sair / Bloquear Tela"):
        st.session_state.autenticado = False
        st.rerun()

# --- ABAS DA OPERAÇÃO ---
tab_painel, tab_baixa, tab_historico = st.tabs([
    "🟢 Prontos para Retirar", 
    "✅ Registrar Retirada (Balcão)", 
    "📋 Histórico de Retiradas"
])

with tab_painel:
    col_m1, col_m2, col_b = st.columns([2, 2, 1])
    with col_m1:
        st.metric("📦 Pedidos Prontos Aguardando Cliente", len(df_pendentes))
    with col_m2:
        st.metric("✅ Retiradas Concluídas", len(df_baixas))
    with col_b:
        if st.button("🔄 Atualizar Tela"):
            st.cache_data.clear()
            st.rerun()

    if not df_pendentes.empty:
        busca = st.text_input("🔍 Buscar por Número da Requisição ou Nome do Cliente:")
        df_exibir = df_pendentes.copy()
        if busca:
            df_exibir = df_exibir[
                df_exibir["Requisicao"].str.contains(busca, case=False, na=False) |
                df_exibir["Cliente"].str.contains(busca, case=False, na=False)
            ]
        st.dataframe(
            df_exibir[["Requisicao", "Dt_Cadastro", "Cliente", "Transportador", "Conferente", "Fim_Conferencia", "Valor"]],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("Nenhum pedido conferido aguardando retirada. Use o menu à esquerda para carregar o CSV do Jacsys.")

with tab_baixa:
    if "enviando_retira" not in st.session_state:
        st.session_state.enviando_retira = False

    if not df_pendentes.empty:
        opcoes_req = ["Selecione o pedido..."] + [
            f"{row['Requisicao']} - {row['Cliente']}" for _, row in df_pendentes.iterrows()
        ]
        escolha = st.selectbox("📋 Selecione a Requisição Pronta:", opcoes_req)
        req_manual = ""
    else:
        escolha = "Selecione o pedido..."
        req_manual = st.text_input("📋 Digite o Número da Requisição:")

    retirado_por = st.text_input("👤 Nome / CPF / Placa de quem retirou:", placeholder="Ex: João Silva - CPF 123.456... ou Placa ABC-1234")
    conferente_balcao = st.text_input("🏷️ Conferente que entregou no balcão:", placeholder="Seu nome")
    obs_retira = st.text_area("📝 Observações (opcional):")

    if st.button("✅ Confirmar Entrega ao Cliente", use_container_width=True, disabled=st.session_state.enviando_retira):
        if escolha != "Selecione o pedido...":
            req_final = escolha.split(" - ")[0].strip()
            cliente_final = escolha.split(" - ", 1)[1].strip()
        else:
            req_final = req_manual.strip()
            cliente_final = "Informado Manualmente"

        if not req_final or not retirado_por.strip() or not conferente_balcao.strip():
            st.error("❌ Preencha a Requisição, quem retirou e o nome do conferente.")
        else:
            st.session_state.enviando_retira = True
            try:
                with st.spinner("Registrando retirada..."):
                    reqs_ja_baixadas = [str(r).strip() for r in aba_baixas.col_values(2)[1:]]
                    if req_final in reqs_ja_baixadas:
                        st.warning(f"⚠️ A Requisição {req_final} já foi baixada anteriormente!")
                    else:
                        agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")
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

with tab_historico:
    if not df_baixas.empty:
        st.dataframe(df_baixas.iloc[::-1], use_container_width=True, hide_index=True)
    else:
        st.info("Nenhuma retirada registrada ainda.")
