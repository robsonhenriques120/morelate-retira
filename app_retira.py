import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo
import io
import unicodedata

st.set_page_config(
    page_title="Morelate - Controle de Retira",
    page_icon="🏪",
    layout="wide",
    initial_sidebar_state="expanded"
)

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

# --- 2. VISUAL ---
st.markdown("""
    <style>
    .header-card {
        background-color: #0B6E31;
        padding: 16px;
        border-radius: 12px;
        text-align: center;
        margin-bottom: 20px;
    }
    .header-title { color: #FFFFFF; font-size: 24px; font-weight: 700; margin: 0; }
    .header-subtitle { color: #D9F2E2; font-size: 14px; margin-top: 4px; }
    div.stButton > button:first-child {
        background-color: #0B6E31;
        color: white;
        font-weight: bold;
        border-radius: 8px;
        border: none;
    }
    </style>
""", unsafe_allow_html=True)

# --- 3. CONEXÃO GOOGLE SHEETS ---
@st.cache_resource
def conectar_google_sheets():
    escopos = gspread.auth.DEFAULT_SCOPES
    credenciais_dict = dict(st.secrets["connections"]["gsheets"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    
    planilha = cliente.open_by_key("1I3V8UxkeQyP1tO7TZIVbQk7HQrxv-FSsz5l3ChCMsV4")
    abas = [a.title for a in planilha.worksheets()]
    
    if "Retira_253" not in abas:
        aba_pedidos = planilha.add_worksheet(title="Retira_253", rows="3000", cols="10")
        aba_pedidos.append_row([
            "Requisicao", "NFe", "Data", "Cliente", "Vendedor", 
            "Qtd_Itens", "Status", "Fim_Conferencia", "Atualizado_Em"
        ])
    else:
        aba_pedidos = planilha.worksheet("Retira_253")
        
    if "Retira_Baixas" not in abas:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="3000", cols="6")
        aba_baixas.append_row([
            "Data_Hora_Retirada", "Requisicao", "Cliente", 
            "Retirado_Por", "Conferente_Balcao", "Observacao"
        ])
    else:
        aba_baixas = planilha.worksheet("Retira_Baixas")
        
    return aba_pedidos, aba_baixas

@st.cache_data(ttl=15)
def ler_abas(_aba_pedidos, _aba_baixas):
    return pd.DataFrame(_aba_pedidos.get_all_records()), pd.DataFrame(_aba_baixas.get_all_records())

def sem_acento(txt):
    return ''.join(c for c in unicodedata.normalize('NFD', str(txt)) if unicodedata.category(c) != 'Mn')

# --- 4. LEITURA DO ARQUIVO CNS_253_01 ---
def ler_csv_253(arquivo):
    texto = arquivo.getvalue().decode("latin1", errors="ignore")
    linhas = texto.splitlines()
    
    # Acha a linha exata onde está o cabeçalho (contém Requisicao e Cliente)
    idx_header = None
    for i, linha in enumerate(linhas[:25]):
        l_norm = sem_acento(linha).lower()
        if "requisi" in l_norm and "cliente" in l_norm:
            idx_header = i
            break
            
    if idx_header is None:
        raise ValueError("Não encontrei a linha de cabeçalho com 'Requisição' e 'Cliente' neste arquivo.")

    sep = ";" if linhas[idx_header].count(";") >= linhas[idx_header].count(",") else ","
    df = pd.read_csv(io.StringIO(texto), sep=sep, skiprows=idx_header, dtype=str)
    df.columns = [sem_acento(c).strip().replace('"', '') for c in df.columns]

    # Filtra linhas válidas com número de Requisição
    df = df.dropna(subset=["Requisicao"]).copy()
    df["Requisicao"] = df["Requisicao"].str.strip()
    df = df[df["Requisicao"].str.isdigit()]

    # Remove Canceladas
    if "Status" in df.columns:
        df = df[~df["Status"].fillna("").apply(sem_acento).str.upper().str.contains("CANCELAD")].copy()

    # Filtra apenas Retira/Balcão (coluna MotoBoy vazia)
    if "MotoBoy" in df.columns:
        mb = df["MotoBoy"].fillna("").str.strip()
        df = df[mb.isin(["", "nan", "None"])].copy()

    if df.empty:
        return pd.DataFrame()

    def limpar_dt(v):
        s = str(v).strip()
        return "" if (not s or s.startswith("00/01/1900") or s.lower() == "nan") else s

    df["Fim_Conf"] = df["Fim Conf."].apply(limpar_dt) if "Fim Conf." in df.columns else ""
    df["NFe_Limpa"] = df["NF-e"].fillna("").str.strip().replace("nan", "") if "NF-e" in df.columns else ""
    df["Data_Limpa"] = df["Data"].fillna("").str.strip().replace("nan", "") if "Data" in df.columns else ""
    df["Cliente_Limpo"] = df["Cliente"].fillna("").str.strip().replace("nan", "") if "Cliente" in df.columns else ""
    df["Vend_Limpo"] = df["Vendedor"].fillna("").str.strip().replace("nan", "") if "Vendedor" in df.columns else ""

    # Agrupa itens da mesma requisição
    resumo = df.groupby("Requisicao", as_index=False).agg(
        NFe=("NFe_Limpa", "first"),
        Data=("Data_Limpa", "first"),
        Cliente=("Cliente_Limpo", "first"),
        Vendedor=("Vend_Limpo", "first"),
        Qtd_Itens=("Requisicao", "count"),
        Fim_Conferencia=("Fim_Conf", "max")
    )
    resumo["Qtd_Itens"] = resumo["Qtd_Itens"].astype(str)
    resumo["Status"] = resumo["Fim_Conferencia"].apply(lambda x: "🟢 PRONTO" if x != "" else "🟡 EM SEPARAÇÃO")
    
    return resumo[["Requisicao", "NFe", "Data", "Cliente", "Vendedor", "Qtd_Itens", "Status", "Fim_Conferencia"]]

# --- 5. INTERFACE ---
st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão - Morelate</p>
        <p class="header-subtitle">Acompanhamento de Pedidos e Registro de Retirada</p>
    </div>
""", unsafe_allow_html=True)

aba_pedidos, aba_baixas = conectar_google_sheets()
df_pedidos, df_baixas = ler_abas(aba_pedidos, aba_baixas)

if not df_pedidos.empty:
    df_pedidos["Requisicao"] = df_pedidos["Requisicao"].astype(str).str.strip()
    baixadas = set(df_baixas["Requisicao"].astype(str).str.strip()) if not df_baixas.empty else set()
    df_pendentes = df_pedidos[~df_pedidos["Requisicao"].isin(baixadas)].iloc[::-1].copy()
else:
    df_pendentes = pd.DataFrame(columns=["Status", "Requisicao", "NFe", "Data", "Cliente", "Vendedor", "Qtd_Itens", "Fim_Conferencia"])

# Barra Lateral: Upload
with st.sidebar:
    st.header("📥 Atualizar Pedidos")
    arquivo = st.file_uploader("Suba o CSV (CNS_253_01):", type=["csv"])
    if arquivo is not None:
        if st.button("🚀 Carregar no Painel", use_container_width=True):
            try:
                df_novo = ler_csv_253(arquivo)
                if df_novo.empty:
                    st.warning("⚠️ Nenhum pedido de Retira/Balcão encontrado neste arquivo.")
                else:
                    if not df_pedidos.empty:
                        mantidos = df_pedidos[~df_pedidos["Requisicao"].isin(set(df_novo["Requisicao"]))].copy()
                    else:
                        mantidos = pd.DataFrame()
                    
                    df_novo["Atualizado_Em"] = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")
                    df_final = pd.concat([mantidos, df_novo], ignore_index=True)
                    
                    aba_pedidos.clear()
                    aba_pedidos.append_row(["Requisicao", "NFe", "Data", "Cliente", "Vendedor", "Qtd_Itens", "Status", "Fim_Conferencia", "Atualizado_Em"])
                    aba_pedidos.append_rows(df_final.astype(str).values.tolist())
                    
                    st.success(f"✅ {len(df_novo)} pedidos atualizados!")
                    st.cache_data.clear()
                    st.rerun()
            except Exception as e:
                st.error(f"Erro ao ler arquivo: {e}")

    st.divider()
    if st.button("🔒 Sair"):
        st.session_state.autenticado = False
        st.rerun()

# Abas
aba1, aba2, aba3 = st.tabs(["📦 Pedidos no Balcão", "✅ Registrar Retirada", "📋 Histórico"])

with aba1:
    c1, c2, c3 = st.columns(3)
    c1.metric("📦 Aguardando Retirada", len(df_pendentes))
    c2.metric("✅ Retirados", len(df_baixas))
    if c3.button("🔄 Atualizar Tela"):
        st.cache_data.clear()
        st.rerun()

    busca = st.text_input("🔍 Buscar por Requisição, NF-e, Cliente ou Vendedor:")
    df_tela = df_pendentes.copy()
    if busca and not df_tela.empty:
        mask = (
            df_tela["Requisicao"].astype(str).str.contains(busca, case=False, na=False) |
            df_tela["NFe"].astype(str).str.contains(busca, case=False, na=False) |
            df_tela["Cliente"].astype(str).str.contains(busca, case=False, na=False) |
            df_tela["Vendedor"].astype(str).str.contains(busca, case=False, na=False)
        )
        df_tela = df_tela[mask]

    st.dataframe(
        df_tela[["Status", "Requisicao", "NFe", "Data", "Cliente", "Vendedor", "Qtd_Itens", "Fim_Conferencia"]],
        use_container_width=True,
        hide_index=True
    )

with aba2:
    if not df_pendentes.empty:
        lista = ["Selecione..."] + [f"{r['Requisicao']} - {r['Cliente']} (NF: {r['NFe']})" for _, r in df_pendentes.iterrows()]
        sel = st.selectbox("📋 Selecione o Pedido:", lista)
        req_dig = ""
    else:
        sel = "Selecione..."
        req_dig = st.text_input("📋 Número da Requisição:")

    quem = st.text_input("👤 Quem retirou (Nome / CPF / Placa):")
    conf = st.text_input("🏷️ Conferente do Balcão:")
    obs = st.text_area("📝 Observação (opcional):")

    if st.button("✅ Confirmar Retirada", use_container_width=True):
        if sel != "Selecione...":
            req_ok, _, resto = sel.partition(" - ")
            cli_ok, _, _ = resto.partition(" (NF:")
        else:
            req_ok = req_dig.strip()
            cli_ok = "Manual"

        if not req_ok or not quem.strip() or not conf.strip():
            st.error("❌ Preencha o pedido, quem retirou e o conferente.")
        else:
            agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")
            aba_baixas.append_row([agora, req_ok.strip(), cli_ok.strip(), quem.strip(), conf.strip(), obs.strip()])
            st.success(f"✅ Baixa da requisição {req_ok.strip()} registrada!")
            st.cache_data.clear()
            st.rerun()

with aba3:
    if not df_baixas.empty:
        st.dataframe(df_baixas.iloc[::-1], use_container_width=True, hide_index=True)
    else:
        st.info("Nenhuma retirada registrada ainda.")
