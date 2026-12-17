# Ponto Estágio

Sistema de controle de ponto para estagiários e bolsistas, com registro de entrada e saída por geolocalização, acompanhamento de horas e gestão de folhas mensais. A interface está em português e pode ser utilizada no computador ou no celular.

## Funcionalidades

| Perfil | Recursos disponíveis |
| --- | --- |
| Estagiário ou bolsista | Registrar entrada e saída, consultar os registros do dia, acompanhar as horas do mês, baixar a folha mensal em PDF ou Excel e enviar a folha assinada. |
| Gestor | Acompanhar a equipe, cadastrar pessoas e locais autorizados, configurar feriados e recessos, consultar históricos, ajustar horários com justificativa, analisar batidas externas, fechar competências e aprovar ou recusar folhas assinadas. |

O sistema oferece jornadas de **4 ou 6 horas**, histórico individual, registro das decisões do gestor e acesso aos documentos restrito ao titular e aos gestores.

## Interfaces do sistema

Capturas da interface atual com dados fictícios de demonstração. Clique nas imagens para visualizá-las em tamanho original.

### Login

Acesso de gestores, estagiários e bolsistas com usuário e senha fornecidos pela instituição.

[![Tela de login com a identidade visual do Senac Labs e campos de usuário e senha](docs/interfaces/login-desktop-5d3ee15d.png)](docs/interfaces/login-desktop-5d3ee15d.png)

### Visão geral do gestor — desktop

Painel com indicadores da equipe, pessoas cadastradas, análise de folhas enviadas e histórico individual de registros de ponto.

[![Painel atual do gestor com a identidade visual do Senac Labs, equipe, aprovação de folhas e histórico de ponto](docs/interfaces/gestor-desktop-ba86e3bc.png)](docs/interfaces/gestor-desktop-ba86e3bc.png)

### Meu ponto — celular

Interface do estagiário ou bolsista para registrar entrada e saída com geolocalização, consultar os registros do dia e acompanhar as horas do mês.

[![Tela atual Meu ponto no celular com a identidade visual do Senac Labs, relógio, registro de entrada e resumo das horas](docs/interfaces/meu-ponto-mobile-8984e8c9.png)](docs/interfaces/meu-ponto-mobile-8984e8c9.png)

## Instalação no Windows

Tenha o Git e o Python instalados. Recomenda-se Python 3.12 a 3.14. O sistema utiliza Django e banco SQLite na instalação local.

No PowerShell, baixe o projeto e prepare o ambiente:

```powershell
git clone https://github.com/JacksonRicardo/ponto-estagio.git
cd ponto-estagio
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

Se o projeto já estiver no computador, abra o PowerShell na pasta do projeto e comece em `python -m venv .venv`.

O comando `createsuperuser` cria a primeira conta de gestor e solicita usuário e senha. Acesse http://127.0.0.1:8000 e entre com essa conta.

Para iniciar o sistema nas próximas vezes, execute na pasta do projeto:

```powershell
.\iniciar.ps1
```

## Configuração inicial

1. Cadastre a instituição, CNPJ e endereço.
2. Cadastre os locais autorizados com endereço, município/UF, latitude, longitude, raio permitido e precisão máxima da localização. Use **Usar minha localização atual** para preencher as coordenadas e confira os valores antes de salvar.
3. Cadastre estagiários e bolsistas com usuário, senha, matrícula, setor, função, local autorizado, período do vínculo e jornada de **4 ou 6 horas por dia**.
4. Cadastre os feriados, recessos e pontos facultativos observados pela instituição. Associe a um local para aplicar apenas àquela unidade ou deixe sem local para aplicar a todas. Os feriados nacionais fixos são considerados automaticamente; as demais datas devem ser configuradas para cada ano.

## Como funciona

### Registro de ponto

Cada pessoa acessa a própria conta e, em **Meu ponto**, permite o uso da localização no navegador para registrar **entrada → saída**. O horário é definido pelo servidor e exibido no horário de Brasília.

A localização é solicitada somente no momento do registro. Dentro do raio autorizado, a batida é validada automaticamente. Fora dele, o registro fica aguardando aprovação do gestor. Uma localização com precisão insuficiente precisa ser obtida novamente antes do envio.

Para usar a geolocalização no celular ou em outra máquina, o sistema precisa estar disponível por **HTTPS**. O endereço `localhost` permite o uso local durante a instalação.

Fins de semana, datas de dispensa e períodos fora do vínculo bloqueiam os registros comuns. O fluxo diário utiliza entrada e saída; o intervalo é autogerenciado, sem desconto automático. Intervalos antigos registrados continuam sendo considerados. A jornada deve começar e terminar no mesmo dia.

### Acompanhamento e ajustes

A pessoa acompanha os registros do dia, as horas realizadas, as horas previstas e as pendências. A previsão considera os dias úteis dentro do vínculo, descontando feriados e recessos, até a data atual.

O gestor consulta a equipe nos grupos **Bolsistas** e **Estagiários**. Ao clicar no avatar de uma pessoa, abre o histórico individual, com paginação de 10 registros. Horários esquecidos ou incompletos podem ser ajustados com justificativa.

Em **Aprovação de outras localidades**, o gestor aprova ou recusa batidas externas com uma justificativa de 10 a 500 caracteres. O sistema preserva o horário e a localização originais e identifica o responsável pela decisão. As horas dos dias com localidade pendente só entram no total após a aprovação; batidas recusadas permanecem no histórico sem contar como jornada.

### Folha mensal e fechamento

Em **Minha folha mensal**, o estagiário ou bolsista consulta os horários e totais da competência e baixa a folha em **PDF ou Excel**. O gestor também acessa as folhas de cada pessoa pelo painel da equipe.

Depois do término do mês, o gestor confere os registros e fecha a competência. Batidas incompletas e localidades aguardando aprovação precisam ser resolvidas antes do fechamento. Os dados da folha fechada são preservados para consulta.

### Envio e aprovação da folha assinada

1. Em **Minha folha mensal → Fechamento e assinatura**, a pessoa baixa a folha, confere os dados, assina e envia um **PDF de até 5 MB**.
2. O envio pode ser feito para a competência atual e meses anteriores dentro do vínculo.
3. O gestor acessa **Visão geral → Folhas recebidas para aprovação**, baixa o documento e aprova ou recusa com justificativa.
4. O titular acompanha o status, a justificativa e o responsável pela análise na própria folha.
5. Enquanto houver um envio em análise, outro envio da mesma competência fica bloqueado. Após a decisão, é possível enviar uma nova versão, mantendo os arquivos e as decisões anteriores.

A aprovação do PDF e o fechamento dos registros são etapas independentes. A conferência do conteúdo e da assinatura é feita pelo gestor; o sistema armazena o documento e o resultado da análise.

## Instalação em servidor

Prepare o ambiente e o banco conforme os passos de instalação. Configure as variáveis de ambiente do servidor usando [.env.example](.env.example) como referência. O arquivo `.env` não é carregado automaticamente.

| Variável | Configuração |
| --- | --- |
| `DJANGO_DEBUG` | Defina como `0` em produção. |
| `DJANGO_SECRET_KEY` | Defina uma chave secreta própria para a instalação. |
| `DJANGO_ALLOWED_HOSTS` | Informe os domínios permitidos, separados por vírgula. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Informe as origens HTTPS autorizadas, separadas por vírgula. |
| `DJANGO_TRUST_PROXY` | Use `1` somente quando o proxy confiável sobrescrever o cabeçalho `X-Forwarded-Proto`. |

Reúna os arquivos estáticos e inicie o servidor WSGI:

```powershell
.\.venv\Scripts\python.exe manage.py collectstatic --noinput
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 config.wsgi:application
```

Configure um proxy web com **HTTPS**, encaminhando as requisições para o Waitress e servindo os arquivos de `staticfiles/`. O comando `runserver` é destinado à execução local.

Mantenha `private_uploads/` e `db.sqlite3` fora do acesso público. Faça backup do banco e dos documentos enviados em conjunto.

---

Desenvolvido com dedicação por Jackson Ricardo.
