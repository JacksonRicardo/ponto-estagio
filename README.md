# Ponto Estágio

Aplicação Django 5.2 LTS, HTML, CSS e Bootstrap 5, em português. Desenvolvida a partir da estrutura de `Pontos estágiário (1).xlsx`. Banco SQLite para execução local; Python 3.12 a 3.14 recomendado.

## Interfaces do sistema

Capturas de demonstração com dados fictícios. Clique nas imagens para visualizá-las em tamanho original.

### Visão geral do gestor — desktop

Painel com indicadores da equipe, pessoas cadastradas, acesso às folhas mensais e últimos registros de ponto.

[![Visão geral do gestor no desktop, com indicadores, lista da equipe e últimos registros de ponto](docs/previa-desktop.png)](docs/previa-desktop.png)

### Meu ponto — celular

Interface do estagiário ou bolsista para registrar entrada e saída com geolocalização, consultar os registros do dia e acompanhar as horas do mês.

[![Tela Meu ponto no celular, com relógio, botão para registrar entrada e resumo das horas do mês](docs/previa-mobile.png)](docs/previa-mobile.png)

## Executar no Windows

```powershell
cd C:\Users\SuporteTE\Desktop\ponto-estagio
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

Abra http://127.0.0.1:8000 e entre com o gestor criado. Nas próximas execuções, use `iniciar.ps1`. Não há senha padrão. Opcional: `python manage.py seed_demo` solicita uma senha e cria contas de demonstração; as coordenadas de demonstração NÃO estão autorizadas para batidas.

## Configuração inicial

1. Cadastre a instituição, CNPJ e endereço.
2. Cadastre um local autorizado com endereço, município/UF, latitude, longitude, raio em metros e incerteza máxima aceita. O botão “Usar minha localização atual” preenche as coordenadas; confira antes de salvar. Não há geocodificação automática de endereço.
3. Cadastre estagiários/bolsistas com usuário, senha, matrícula, setor, função, local autorizado, início/fim do vínculo e jornada diária de **4 ou 6 horas**, selecionando uma única opção.
4. Cadastre os feriados estaduais, municipais, religiosos, recessos e pontos facultativos observados pela unidade. Um cadastro sem local aplica-se a todos os locais; com local aplica-se apenas àquela unidade. Datas são específicas de cada ano.
5. Cada pessoa entra em sua conta e registra **entrada → saída**. O intervalo é autogerenciado, sem batidas ou desconto automático. Intervalos registrados anteriormente continuam no histórico e são descontados; um intervalo antigo iniciado ainda pode ser concluído. Fins de semana, datas de dispensa e períodos fora do vínculo bloqueiam batidas comuns.
6. O gestor consulta o histórico separado em **Bolsistas** e **Estagiários**: clique no avatar de uma pessoa para abrir seus registros, paginados de 10 em 10. Na seção **Aprovação de outras localidades**, aprove ou recuse batidas externas com justificativa de 10 a 500 caracteres. Horário e coordenadas originais são preservados; a decisão registra gestor e data. Também é possível ajustar horários esquecidos com justificativa, sem inventar coordenadas.
7. Após o mês terminar, o gestor confere as pendências e fecha a competência. Sem registro é uma ausência informativa; batidas incompletas e localidades aguardando aprovação impedem o fechamento. O fechamento dos registros e a aprovação dos documentos enviados são ações separadas.
8. Em **Minha folha mensal → Fechamento e assinatura**, o estagiário ou bolsista baixa a folha, confere, assina e anexa um **PDF de até 5 MB**. O envio está disponível para a competência atual e meses anteriores dentro do vínculo. O PDF gerado não traz texto de “prévia”. O arquivo fica aguardando análise em **Visão geral → Folhas recebidas para aprovação**, onde o gestor pode baixá-lo, aprovar ou recusar com justificativa.
9. O titular acompanha o status, a justificativa e o gestor responsável na própria folha. Enquanto houver um envio pendente da competência, outro envio é bloqueado. Após a análise, é possível enviar uma nova versão, preservando todos os arquivos e decisões anteriores. Downloads ficam restritos ao titular e aos gestores. A aplicação não verifica autoria ou assinatura criptográfica do PDF anexado.

## Planilha analisada

Veja `docs/analise-planilha.md`. Foram identificadas 18 abas, 17 pessoas nomeadas e um modelo sem nome; campos de empregador/CNPJ, endereço, competência, empregado, função, setor, entrada, almoço/retorno, saída, extras e assinatura. Existem cabeçalhos e colunas deslocados entre abas, competências sem ano e calendários inconsistentes. Nenhuma marcação antiga ou localização foi presumida.

Analisar os nomes, sem alterar o banco:

```powershell
.\.venv\Scripts\python.exe manage.py import_workbook 'C:\Users\SuporteTE\Downloads\Pontos estágiário (1).xlsx'
```

Para importar as pessoas depois de confirmar o local e a data inicial:

```powershell
.\.venv\Scripts\python.exe manage.py import_workbook 'C:\Users\SuporteTE\Downloads\Pontos estágiário (1).xlsx' --apply --workplace 1 --start-date 2026-11-01
```

O comando é transacional e não duplica nomes já importados. Importa **todos** para o local explicitamente escolhido: revise a unidade de cada pessoa antes de ativar, pois algumas abas mencionam Mossoró e trazem endereço de Natal. Pessoas importadas ficam inativas, sem senha utilizável e com matrícula provisória. Edite e defina senha, matrícula real, jornada, função, local e vínculo; somente depois ative. O original não é alterado nem incluído no pacote.

## Cálculos e geolocalização

- O horário aceito é o do servidor, em UTC, exibido em `America/Sao_Paulo`. Não são aceitos horários enviados pelo navegador para batidas comuns. Turnos que cruzam a meia-noite não são suportados nesta versão.
- Distância calculada no servidor pela fórmula de Haversine. Dentro do raio, a batida é validada automaticamente. Fora do raio, bolsistas e estagiários podem registrar a batida, que fica aguardando aprovação do gestor. A precisão informada pelo aparelho continua limitada ao valor cadastrado. São guardados latitude/longitude aproximadas, precisão, distância e uma cópia do local de referência; sem endereço externo identificado, a tela mostra as coordenadas em vez de atribuir o endereço da unidade à batida externa.
- As horas de um dia com localidade pendente não entram no total até a análise. Batidas recusadas permanecem no histórico e não contam como jornada; eventuais horários incompletos devem ser corrigidos pelo gestor. A sequência de entrada/saída considera as batidas enviadas, permitindo registrar a saída enquanto a entrada aguarda aprovação. A planilha exportada inclui a validação, o gestor, a data e a justificativa na aba de geolocalização.
- A Geolocation API solicita permissão e precisa de **HTTPS** para acesso no celular ou em outra máquina. `localhost` é exceção para desenvolvimento no mesmo aparelho. Acesso por IP de rede em HTTP não habilita localização. A posição do navegador pode ser simulada; ela é evidência aproximada, sem garantia contra fraude. Não há rastreamento contínuo nem consulta a serviço externo de mapas.
- Os feriados nacionais fixos são automáticos, incluindo 20 de novembro a partir de 2024. Paixão de Cristo, Carnaval e Corpus Christi são cadastráveis conforme a regra local ou institucional; a aplicação não presume que sejam dispensas universais. Fontes: [Lei 14.759/2023](https://normas.leg.br/?urn=urn%3Alex%3Abr%3Afederal%3Alei%3A2023-12-21%3B14759), [Geolocation API](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/getCurrentPosition).
- Jornada prevista: segunda a sexta, dentro do vínculo, sem feriados/recessos, até a data corrente. Total realizado considera o tempo entre entrada e saída, sem desconto automático de intervalo. Intervalos antigos efetivamente registrados continuam descontados. Horas são apuradas por dia em minutos inteiros, com exibição em horas. O saldo é informativo; as colunas de extras da planilha não autorizam automaticamente horas extras para estagiários.
- Folhas fechadas preservam dados cadastrais, calendário, horários e posições em JSON, com SHA-256 de referência dos dados. Esse hash não é assinatura digital do PDF nem certificação de integridade independente do banco. Não há reabertura de folha assinada.

## Verificação

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
```

Os 59 testes cobrem envio de PDFs, aprovação e recusa de folhas, preservação de versões e arquivos anteriores, downloads privados, histórico por pessoa e paginação, validação de localidades, auditoria de decisões, horas pendentes, perímetro, precisão, valores não finitos, sequência, jornadas de 4 e 6 horas, intervalos históricos, idempotência, calendário, permissões, CSRF, ajustes, cálculo, fechamento e exportações. O Bootstrap está incluído localmente em `static/vendor`, sem CDN necessária na execução.

As telas também foram verificadas no Chrome em desktop e celular, sem erros JavaScript ou transbordamento horizontal da página. Exemplos fictícios de folha: `docs/exemplo-folha.pdf` e `docs/exemplo-folha.xlsx`. No Windows com Chrome instalado, instale `requirements-dev.txt`: `python tools/qa_browser.py` verifica as telas básicas; `python tools/qa_location_review.py` verifica localidades e histórico; `python tools/qa_sheet_documents.py` verifica envio, download e aprovação/recusa de PDFs. Os testes usam bancos temporários; o teste de documentos também armazena seus arquivos em pasta temporária. Evidências e limites em `docs/validacao.md`.

## Implantação

Defina variáveis do `.env.example` no ambiente real. `DJANGO_DEBUG=0` exige `DJANGO_SECRET_KEY` próprio; use o domínio real em `DJANGO_ALLOWED_HOSTS` e a origem HTTPS em `DJANGO_CSRF_TRUSTED_ORIGINS`. O arquivo `.env` não é carregado automaticamente.

Execute `python manage.py collectstatic --noinput`. Sirva `staticfiles/` pelo proxy web e **não exponha** `private_uploads/` nem `db.sqlite3`. Use HTTPS e um servidor WSGI como Waitress (`.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 config.wsgi:application`) atrás do proxy. Ative `DJANGO_TRUST_PROXY=1` somente se o proxy for confiável e sobrescrever o cabeçalho encaminhado. Não use `runserver` em produção.

Para concorrência maior, configure PostgreSQL e seu driver antes de publicar; SQLite serve ao uso local e baixo volume, e não oferece bloqueio por linha. Faça backup consistente do banco e dos arquivos privados juntos. Defina retenção, acesso e tratamento dos dados de localização com a instituição antes do uso real. O Django Admin mantém as batidas, ajustes e folhas somente para leitura; gestores da aplicação são contas `is_staff`.

Não foi implementada certificação de REP/Portaria 671 nem integração com certificado digital. A adequação ao contrato e às regras aplicáveis deve ser avaliada pela instituição. Este projeto é uma implementação funcional para homologação, ainda sem ensaio de GPS em aparelhos reais ou implantação pública.
