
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
    
    if "Retira_Pedidos_253" not in abas_existentes:
        aba_conf = planilha.add_worksheet(title="Retira_Pedidos_253", rows="3000", cols="12")
        aba_conf.append_row([
            "Requisicao", "NFe", "Data_Pedido", "Cliente", "Vendedor", 
            "Qtd_Itens", "Status_Estoque", "Fim_Conferencia", "Data_Importacao"
        ])
    else:
        aba_conf = planilha.worksheet("Retira_Pedidos_253")
        
    if "Retira_Baixas" not in abas_existentes:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="3000", cols="6")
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

def remover_acentos(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', str(texto)) if unicodedata.category(c) != 'Mn')

def processar_csv_253(arquivo_csv):
    conteudo_bytes = arquivo_csv.getvalue()
    texto = conteudo_bytes.decode("latin1", errors="ignore")
    linhas = texto.splitlines()
    
    # Localiza automaticamente a linha do cabeçalho ("Requisicao")
    linha_cabecalho = 0
    for i, linha in enumerate(linhas[:15]):
        if "requisi" in remover_acentos(linha).lower():
            linha_cabecalho = i
            break
            
    separador = ";" if linhas[linha_cabecalho].count(";") >= linhas[linha_cabecalho].count(",") else ","
    
    df = pd.read_csv(io.StringIO(texto), sep=separador, skiprows=linha_cabecalho, dtype=str)
    df.columns = [remover_acentos(c).strip().replace('"', '') for c in df.columns]
    
    # 1. Limpa linhas inválidas ou rodapé
    df = df.dropna(subset=["Requisicao"]).copy()
    df["Requisicao"] = df["Requisicao"].str.strip()
    df = df[df["Requisicao"].str.isdigit()]
    
    # 2. Remove requisições Canceladas
    if "Status" in df.columns:
        df["Status_Limpo"] = df["Status"].fillna("").apply(remover_acentos).str.upper().str.strip()
        df = df[~df["Status_Limpo"].str.contains("CANCELAD", na=False)].copy()
    
    # 3. Filtra SOMENTE linhas onde MotoBoy está em branco (Balcão e Retira)
    col_motoboy = next((c for c in df.columns if "motoboy" in c.lower()), None)
    if not col_motoboy:
        raise ValueError(f"Coluna 'MotoBoy' não encontrada. Colunas no arquivo: {list(df.columns)}")
        
    df["MotoBoy_Limpo"] = df[col_motoboy].fillna("").astype(str).str.strip()
    df = df[df["MotoBoy_Limpo"].isin(["", "nan", "None", "NULL"])].copy()
    
    if df.empty:
        return pd.DataFrame()

    # 4. Limpa datas fictícias do Jacsys (00/01/1900)
    def limpar_data(val):
        v = str(val).strip()
        if not v or v.startswith("00/01/1900") or v.lower() in ["nan", "none"]:
            return ""
        return v

    df["Fim_Conf_Limpo"] = df["Fim Conf."].apply(limpar_data) if "Fim Conf." in df.columns else ""
    df["NFe_Limpa"] = df["NF-e"].fillna("").str.strip().replace(["nan", "None"], "") if "NF-e" in df.columns else ""
    df["Data_Limpa"] = df["Data"].fillna("").str.strip().replace(["nan", "None"], "") if "Data" in df.columns else ""
    df["Cliente_Limpo"] = df["Cliente"].fillna("").str.strip().replace(["nan", "None"], "") if "Cliente" in df.columns else ""
    df["Vendedor_Limpo"] = df["Vendedor"].fillna("").str.strip().replace(["nan", "None"], "") if "Vendedor" in df.columns else ""

    # 5. Agrupa por Requisição (somando a quantidade de itens do pedido)
    agrupado = df.groupby("Requisicao", as_index=False).agg(
        NFe=("NFe_Limpa", "first"),
        Data_Pedido=("Data_Limpa", "first"),
        Cliente=("Cliente_Limpo", "first"),
        Vendedor=("Vendedor_Limpo", "first"),
        Qtd_Itens=("Requisicao", "count"),
        Fim_Conferencia=("Fim_Conf_Limpo", "max")
    )
    
    agrupado["Qtd_Itens"] = agrupado["Qtd_Itens"].astype(str)
    agrupado["Status_Estoque"] = agrupado["Fim_Conferencia"].apply(
        lambda x: "PRONTO" if x != "" else "EM SEPARACAO"
    )
    
    return agrupado[[
        "Requisicao", "NFe", "Data_Pedido", "Cliente", "Vendedor", 
        "Qtd_Itens", "Status_Estoque", "Fim_Conferencia"
    ]]

# --- CABEÇALHO ---
st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão</p>
        <p class="header-subtitle">Painel de Pedidos Prontos, Separação e Comprovante de Retirada</p>
    </div>
""", unsafe_allow_html=True)

aba_conf, aba_baixas = conectar_planilha_retira()
df_conf, df_baixas = carregar_dados(aba_conf, aba_baixas)

if not df_conf.empty:
    df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
    reqs_baixadas = set(df_baixas["Requisicao"].astype(str).str.strip()) if not df_baixas.empty else set()
    df_ativos = df_conf[~df_conf["Requisicao"].isin(reqs_baixadas)].iloc[::-1].copy()
    
    df_prontos = df_ativos[df_ativos["Status_Estoque"] == "PRONTO"].copy()
    df_separacao = df_ativos[df_ativos["Status_Estoque"] != "PRONTO"].copy()
else:
    df_prontos = pd.DataFrame()
    df_separacao = pd.DataFrame()

# --- BARRA LATERAL (UPLOAD JACSYS 253) ---
with st.sidebar:
    st.header("📥 Alimentar Pedidos (CNS_253)")
    arquivo_csv = st.file_uploader("Selecione o CSV (CNS_253_01):", type=["csv"])
    
    if arquivo_csv is not None:
        if st.button("🚀 Carregar Planilha no Painel", use_container_width=True):
            try:
                df_novo = processar_csv_253(arquivo_csv)
                if df_novo.empty:
                    st.warning("⚠️ Nenhum pedido de Retira/Balcão (MotoBoy em branco) encontrado neste arquivo.")
                else:
                    if not df_conf.empty:
                        df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
                        novas_reqs = set(df_novo["Requisicao"])
                        df_mantidos = df_conf[~df_conf["Requisicao"].isin(novas_reqs)].copy()
                    else:
                        df_mantidos = pd.DataFrame()

                    agora_imp = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")
                    df_novo["Data_Importacao"] = agora_imp
                    
                    df_final = pd.concat([df_mantidos, df_novo], ignore_index=True)
                    aba_conf.clear()
                    aba_conf.append_row([
                        "Requisicao", "NFe", "Data_Pedido", "Cliente", "Vendedor", 
                        "Qtd_Itens", "Status_Estoque", "Fim_Conferencia", "Data_Importacao"
                    ])
                    aba_conf.append_rows(df_final.astype(str).values.tolist())
                    
                    st.success(f"✅ Painel atualizado com {len(df_novo)} pedidos de Retira/Balcão!")
                    st.cache_data.clear()
                    st.rerun()
            except Exception as e:
                st.error(f"Erro ao ler CSV: {e}")

    st.divider()
    if st.button("🔒 Sair / Bloquear Tela"):
        st.session_state.autenticado = False
        st.rerun()

# --- ABAS DA OPERAÇÃO ---
tab_painel, tab_baixa, tab_historico = st.tabs([
    "🟢 Painel do Balcão", 
    "✅ Registrar Retirada (Balcão)", 
    "📋 Histórico de Retiradas"
])

with tab_painel:
    col_m1, col_m2, col_m3, col_b = st.columns(4)
    with col_m1:
        st.metric("🟢 Prontos para Retirar", len(df_prontos))
    with col_m2:
        st.metric("🟡 Em Separação no Estoque", len(df_separacao))
    with col_m3:
        st.metric("✅ Retiradas Concluídas", len(df_baixas))
    with col_b:
        if st.button("🔄 Atualizar Tela"):
            st.cache_data.clear()
            st.rerun()

    busca = st.text_input("🔍 Buscar por Requisição, NF-e, Cliente ou Vendedor:")

    st.subheader("🟢 Prontos para Retirar (Conferidos)")
    if not df_prontos.empty:
        df_exibir_p = df_prontos.copy()
        if busca:
            filtro = (
                df_exibir_p["Requisicao"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_p["NFe"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_p["Cliente"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_p["Vendedor"].astype(str).str.contains(busca, case=False, na=False)
            )
            df_exibir_p = df_exibir_p[filtro]
        st.dataframe(
            df_exibir_p[["Requisicao", "NFe", "Data_Pedido", "Cliente", "Vendedor", "Qtd_Itens", "Fim_Conferencia"]],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("Nenhum pedido pronto aguardando retirada no momento.")

    st.divider()
    st.subheader("🟡 Em Separação / Conferência no Estoque")
    if not df_separacao.empty:
        df_exibir_s = df_separacao.copy()
        if busca:
            filtro_s = (
                df_exibir_s["Requisicao"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_s["NFe"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_s["Cliente"].astype(str).str.contains(busca, case=False, na=False) |
                df_exibir_s["Vendedor"].astype(str).str.contains(busca, case=False, na=False)
            )
            df_exibir_s = df_exibir_s[filtro_s]
        st.dataframe(
            df_exibir_s[["Requisicao", "NFe", "Data_Pedido", "Cliente", "Vendedor", "Qtd_Itens"]],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("Nenhum pedido em separação no momento.")

with tab_baixa:
    if "enviando_retira" not in st.session_state:
        st.session_state.enviando_retira = False

    if not df_prontos.empty:
        opcoes_req = ["Selecione o pedido..."] + [
            f"{row['Requisicao']} - {row['Cliente']} (NF: {row['NFe']})" for _, row in df_prontos.iterrows()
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
            parte_req, _, resto = escolha.partition(" - ")
            req_final = parte_req.strip()
            cliente_final, _, _ = resto.partition(" (NF:")
            cliente_final = cliente_final.strip()
        else:
            req_final = req_manual.strip()
            cliente_final = "Informado Manualmente"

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
