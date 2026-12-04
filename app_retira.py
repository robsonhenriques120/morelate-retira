

import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(
    page_title="Morelate - Controle de Retira",
    page_icon="🏪",
    layout="wide"
)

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
    .header-title {
        color: #FFFFFF;
        font-size: 26px;
        font-weight: 700;
        margin: 0;
    }
    .header-subtitle {
        color: #D9F2E2;
        font-size: 14px;
        margin-top: 4px;
    }
    div.stButton > button:first-child {
        background-color: #0B6E31;
        color: white;
        font-size: 16px;
        font-weight: bold;
        border-radius: 10px;
        padding: 10px 20px;
        border: none;
    }
    div.stButton > button:first-child:hover {
        background-color: #085224;
        color: white;
    }
    </style>
""", unsafe_allow_html=True)

@st.cache_resource
def conectar_planilha_retira():
    base_url = "https://www." + "googleapis.com" + "/auth/"
    escopos = [
        base_url + "spreadsheets",
        base_url + "drive"
    ]
    credenciais_dict = dict(st.secrets["connections"]["gsheets"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    
    planilha = cliente.open_by_key("1I3V8UxkeQyP1tO7TZIVbQk7HQrxv-FSsz5l3ChCMsV4")
    abas_existentes = [aba.title for aba in planilha.worksheets()]
    
    if "Retira_Conferidos" not in abas_existentes:
        aba_conf = planilha.add_worksheet(title="Retira_Conferidos", rows="3000", cols="12")
        aba_conf.append_row([
            "Requisicao", "Dt_Cadastro", "Cliente", "Transportador", 
            "Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia", "Data_Importacao"
        ])
    else:
        aba_conf = planilha.worksheet("Retira_Conferidos")
        
    if "Retira_Baixas" not in abas_existentes:
        aba_baixas = planilha.add_worksheet(title="Retira_Baixas", rows="3000", cols="8")
        aba_baixas.append_row([
            "Data_Hora_Retirada", "Requisicao", "Cliente", "Status",
            "Motivo_Cancelamento", "Retirado_Por", "Conferente_Balcao", "Observacao"
        ])
    else:
        aba_baixas = planilha.worksheet("Retira_Baixas")
        
    return aba_conf, aba_baixas

def obter_serie_coluna(df, palavras_chave, padrao="-"):
    for col in df.columns:
        col_limpa = str(col).lower().replace(".", "").replace(" ", "").replace("º", "").replace("°", "")
        for chave in palavras_chave:
            if chave in col_limpa:
                serie = df[col].fillna(padrao).astype(str).str.strip()
                return serie.replace({"": padrao, "00/01/1900": padrao, "nan": padrao})
    return pd.Series([padrao] * len(df), index=df.index)

def processar_csv_jacsys(arquivo_csv):
    try:
        df = pd.read_csv(arquivo_csv, sep=";", encoding="utf-8-sig", dtype=str)
    except UnicodeDecodeError:
        arquivo_csv.seek(0)
        df = pd.read_csv(arquivo_csv, sep=";", encoding="latin1", dtype=str)
    
    df.columns = [str(c).strip() for c in df.columns]
    
    col_req = [c for c in df.columns if "Requisi" in c]
    col_req_nome = col_req[0] if col_req else df.columns[1]
    
    # Remove rodapé de total e linhas inválidas
    df = df.dropna(subset=[col_req_nome]).copy()
    df[col_req_nome] = df[col_req_nome].astype(str).str.strip()
    df = df[df[col_req_nome].str.isdigit()]
    
    # Filtra apenas RETIRA e BALCAO
    transp = obter_serie_coluna(df, ["transportador"])
    df["Transportador_Limpo"] = transp
    df = df[df["Transportador_Limpo"].str.contains("RETIRA|BALCAO", case=False, na=False)]
    
    # Remove duplicidades de múltiplos separadores mantendo a primeira ocorrência
    df = df.drop_duplicates(subset=[col_req_nome], keep="first")
    
    colunas_finais = pd.DataFrame({
        "Requisicao": df[col_req_nome],
        "Dt_Cadastro": obter_serie_coluna(df, ["dtcadastro", "cadastro"]),
        "Cliente": obter_serie_coluna(df, ["cliente"]),
        "Transportador": df["Transportador_Limpo"],
        "Separador": obter_serie_coluna(df, ["separador"]),
        "Fim_Separacao": obter_serie_coluna(df, ["fimsep"]),
        "Conferente": obter_serie_coluna(df, ["conferente"]),
        "Fim_Conferencia": obter_serie_coluna(df, ["fimconf"])
    })
    return colunas_finais

st.markdown("""
    <div class="header-card">
        <p class="header-title">🏪 Controle de Retira & Balcão</p>
        <p class="header-subtitle">Painel de Pedidos Prontos, Comprovante e Ocorrências</p>
    </div>
""", unsafe_allow_html=True)

try:
    aba_conf, aba_baixas = conectar_planilha_retira()
    dados_conf = aba_conf.get_all_records()
    dados_baixas = aba_baixas.get_all_records()
except Exception as e:
    st.cache_resource.clear()
    st.error(f"Conexão interrompida. Clique no botão abaixo para reconectar. Detalhe: {e}")
    if st.button("🔄 Reconectar ao Google Sheets"):
        st.rerun()
    st.stop()

df_conf = pd.DataFrame(dados_conf)
df_baixas = pd.DataFrame(dados_baixas)

if not df_conf.empty:
    df_conf["Requisicao"] = df_conf["Requisicao"].astype(str).str.strip()
    for col_nova in ["Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia", "Dt_Cadastro", "Cliente", "Transportador", "Data_Importacao"]:
        if col_nova not in df_conf.columns:
            df_conf[col_nova] = "-"
        else:
            df_conf[col_nova] = df_conf[col_nova].astype(str).replace("", "-")
            
    reqs_baixadas = set()
    if not df_baixas.empty:
        reqs_baixadas = set(df_baixas["Requisicao"].astype(str).str.strip())
    df_pendentes = df_conf[~df_conf["Requisicao"].isin(reqs_baixadas)].copy()
else:
    df_pendentes = pd.DataFrame()

tab_painel, tab_baixa, tab_historico = st.tabs([
    "🟢 Prontos para Retirar", 
    "✅ Registrar Retirada / Cancelamento", 
    "📋 Histórico do Balcão"
])

with tab_painel:
    col_m1, col_m2, col_b = st.columns(3)
    with col_m1:
        st.metric("📦 Pedidos Prontos Aguardando Cliente", len(df_pendentes))
    with col_m2:
        st.metric("✅ Registros Concluídos no Balcão", len(df_baixas))
    with col_b:
        if st.button("🔄 Atualizar Tela"):
            st.rerun()

    if not df_pendentes.empty:
        busca = st.text_input("🔍 Buscar por Requisição ou Nome do Cliente:")
        df_exibir = df_pendentes.copy()
        if busca:
            df_exibir = df_exibir[
                df_exibir["Requisicao"].str.contains(busca, case=False, na=False) |
                df_exibir["Cliente"].str.contains(busca, case=False, na=False)
            ]
        
        tabela_balcao = df_exibir[[
            "Requisicao", "Dt_Cadastro", "Cliente", "Transportador",
            "Separador", "Fim_Separacao", "Conferente", "Fim_Conferencia"
        ]].rename(columns={
            "Requisicao": "Requisição",
            "Dt_Cadastro": "Data Pedido",
            "Cliente": "Cliente",
            "Transportador": "Modalidade",
            "Separador": "Separador",
            "Fim_Separacao": "Fim Separação",
            "Conferente": "Conferente",
            "Fim_Conferencia": "Fim Conferência"
        })
        
        st.dataframe(
            tabela_balcao.iloc[::-1],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("Nenhum pedido conferido aguardando retirada no momento. Suba o CSV do Jacsys na barra lateral para atualizar.")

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

    status_balcao = st.radio("📌 Status no Balcão:", ["🟢 Pedido Entregue OK", "🔴 Cancelado / Recusado no Balcão"], horizontal=True)

    motivo_canc = "N/A"
    if status_balcao == "🔴 Cancelado / Recusado no Balcão":
        motivo_canc = st.selectbox(
            "⚠️ Motivo Real do Cancelamento:",
            [
                "Selecione...",
                "Erro na nota / Boleto / Preço divergente",
                "Pedido Duplicado / Cliente não pediu",
                "Mercadoria errada / Faltando / Avariada",
                "Demora na separação / Cliente não quis esperar",
                "Cliente desistiu / Sem dinheiro ou espaço"
            ]
        )
        retirado_por = st.text_input("👤 Nome do Cliente / Portador (opcional):", value="CANCELADO NO BALCAO")
    else:
        retirado_por = st.text_input("👤 Nome / CPF / Placa de quem retirou:", placeholder="Ex: João Silva - CPF 123.456... ou Placa ABC-1234")

    conferente_balcao = st.text_input("🏷️ Conferente que atendeu no balcão:", placeholder="Seu nome")
    obs_retira = st.text_area("📝 Observações (opcional):")

    if st.button("✅ Confirmar Registro no Balcão", use_container_width=True, disabled=st.session_state.enviando_retira):
        if escolha != "Selecione o pedido...":
            partes = escolha.split(" - ", 1)
            req_final = partes[0].strip()
            cliente_final = partes[1].strip() if len(partes) > 1 else ""
        else:
            req_final = req_manual.strip()
            cliente_final = "Informado Manualmente"

        if not req_final or not conferente_balcao.strip():
            st.error("❌ Preencha a Requisição e o nome do conferente.")
