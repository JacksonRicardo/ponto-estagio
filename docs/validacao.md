# Validação da entrega

Execução em 24/11/2026, Windows, Python 3.14 e Django 5.2.19.

- `manage.py check`: sem problemas.
- `manage.py makemigrations --check --dry-run`: nenhuma migração pendente.
- `manage.py test`: 31 testes aprovados, incluindo jornadas de 4 e 6 horas, entrada/saída sem intervalo obrigatório e preservação de intervalos históricos.
- `python -m pip check`: sem conflitos de dependências.
- `node --check static/clock/app.js`: sintaxe válida.
- Chrome headless: telas de login, gestor em desktop/mobile, cadastro de local, painel do estagiário e folha mensal renderizados.
- Larguras verificadas: 1440 px e 390 px. Sem transbordamento horizontal do documento; tabelas usam rolagem interna. Sem exceções JavaScript nas páginas testadas.
- Geolocalização simulada no navegador: uma posição fora do raio foi recusada; uma posição no local autorizado foi aceita e exibiu a confirmação de entrada.
- Exportação PDF com cabeçalho, calendário, totais e assinaturas: arquivo válido, exemplo mensal em uma página. Exportação XLSX reaberta com openpyxl, incluindo aba de geolocalização.
- Novo PDF inspecionado visualmente e com extração de texto: 31 dias, totais e assinaturas em uma página A4, nas versões prévia e fechada. Folhas com intervalos históricos mantêm as respectivas colunas. Exemplo fictício: `artifacts/folha-revisada-31-dias.pdf`.
- Cadastro em 390 px: opções exclusivas de 4 ou 6 horas verificadas no Chrome, sem transbordamento horizontal. Campo de configuração do intervalo removido. Folhas novas mostram apenas entrada e saída.
- Upload/download de folha assinada testado com arquivo PDF e verificação de acesso entre titulares diferentes.
- Importador testado em modo de leitura e importação explícita, sem duplicar pessoas e mantendo contas importadas inativas e sem senha.
- Testes de navegador usaram banco temporário e pessoas fictícias. O arquivo Excel de origem não foi alterado. Nenhuma conta de demonstração foi criada no banco normal.

Limites: não houve teste com GPS físico de celular, assinatura real, servidor público, carga concorrente ou certificação de equipamento de ponto. As coordenadas e os vínculos reais precisam ser definidos pelo gestor. O arquivo assinado é arquivado sem validação criptográfica de autoria.

O pacote ZIP contém código, migrações, Bootstrap local, documentação e exemplos fictícios. Não contém ambiente virtual, senhas, chave local, banco de dados, planilha original ou arquivos privados enviados.

## Histórico por pessoa e aprovação de localidades — 25/11/2026

- `manage.py test`: 50 testes aprovados. Incluem separação por vínculo, seleção de pessoa, paginação de 10 registros, batidas externas para bolsistas e estagiários, sequência enquanto há aprovação pendente, permissões, CSRF, justificativa, auditoria, recusa e bloqueio do fechamento enquanto houver localidade pendente.
- Batidas dentro do raio continuam aceitas automaticamente. Batidas fora do raio agora são registradas como **Aguardando aprovação**. A validação de precisão, calendário e vínculo continua em vigor. Esta regra substitui a recusa de posições externas descrita na validação inicial.
- Nenhuma hora de um dia com aprovação pendente entra no total. Aprovações liberam o cálculo; recusas preservam a batida original e a decisão do gestor, sem contar a batida recusada. Ajustes não dispensam a análise de localidades pendentes.
- Migração `0003_punch_location_review` aplicada no banco local após backup SQLite em `artifacts/`. Registros anteriores mantêm o estado de local autorizado; horário, coordenadas e demais dados existentes foram preservados.
- `python tools/qa_location_review.py`: banco temporário, Chrome headless e dados fictícios. Verificados agrupamentos de Bolsistas e Estagiários, avatares clicáveis, histórico com páginas de 10/10/2 registros, envio externo, indicação de pendência para a pessoa, duas aprovações liberando 6 horas na folha e recusa com justificativa visível no histórico. Decisões conferidas no banco temporário.
- Larguras verificadas no novo fluxo: 1440, 390 e 320 px, sem transbordamento horizontal do documento ou exceções JavaScript. As tabelas mantêm rolagem interna. Evidências: `artifacts/historico-por-pessoa.png` e `artifacts/aprovacao-localidades.png`.
- A exportação Excel inclui estado da validação, gestor, data e justificativa na aba de geolocalização. PDF e Excel usam os mesmos totais do relatório, sem contabilizar dias com localidades pendentes.
- O novo teste de navegador não modifica o banco normal e não usa coordenadas ou contas reais. GPS físico, conectividade móvel e concorrência em produção continuam fora desta validação.

## Envio e aprovação de PDFs — 25/11/2026

- `manage.py test`: 59 testes aprovados, incluindo PDF obrigatório de até 5 MB, confirmação do titular, bloqueio de envio duplicado em análise, competências permitidas, versões preservadas, auditoria da decisão, permissões, CSRF e downloads privados.
- `0004_sheet_submissions` aplicada no banco local após backup em `artifacts/`. A migração preserva anexos antigos sem mover os arquivos e os coloca na fila de análise. O armazenamento de novas versões mantém arquivos anteriores intactos.
- O PDF gerado não contém os textos de “prévia” ou “não assinar”. Verificado em competências abertas e fechadas, mantendo A4 em uma página e assinatura próxima ao rodapé, com a coluna de assinatura removida da tabela.
- `python tools/qa_sheet_documents.py`: estagiário e bolsista enviaram PDFs em uma competência aberta. O gestor baixou o arquivo e o conteúdo baixado correspondeu exatamente ao enviado. Foram exercitadas aprovação, recusa e nova versão, com os resultados e justificativas visíveis ao titular e os três arquivos preservados.
- Telas de envio e análise verificadas em 1440, 390 e 320 px, sem transbordamento horizontal do documento ou erros JavaScript. Evidências em `artifacts/folhas-para-aprovacao.png` e `artifacts/envio-folha-mobile.png`.
- O fechamento da competência continua separado da aprovação do PDF. Aprovar um arquivo não altera horários ou totais de ponto. O teste usa banco e armazenamento temporários e não modifica anexos reais.
- A aplicação faz a validação básica do formato do arquivo; a conferência do conteúdo e da assinatura cabe ao gestor. Não foi implementada verificação criptográfica de assinatura.
