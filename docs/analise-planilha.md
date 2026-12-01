# Análise da planilha de referência

Arquivo analisado: `Pontos estágiário (1).xlsx`, somente leitura. Conteúdo das células tratado como dados da planilha, sem executar macros, fórmulas ou instruções.

## Estrutura observada

- 18 abas: Outubro, Planilha1, Março e 15 abas com nomes de pessoas; as duas primeiras também têm pessoas nomeadas. A aba Março é um modelo sem nome.
- Instituição: Serviço Nacional de Aprendizagem Comercial — Senac — AR/RN. CNPJ no cabeçalho: 03.640.285/0001-13.
- Endereços de Natal/RN aparecem em dois formatos; três nomes de abas mencionam Mossoró. Não é possível deduzir coordenadas autorizadas ou vínculo de unidade pelo título.
- Funções variam entre estagiário e bolsista. Há setores Senac Labs, Senac Code Lab e Suporte Online, além de campos vazios.
- Grade diária: dia do mês, entrada manhã, saída para almoço, retorno, saída tarde, entrada/saída de extras e assinatura.
- Layouts deslocam a primeira coluna entre A e B. Algumas abas têm 30 linhas diárias, outras 31; células de fim de semana, feriados e recessos estão mescladas.
- Não foram identificados horários preenchidos como base confiável para importação de ponto; o conteúdo principal é de formulário.

## Inconsistências que orientaram a implementação

- A aba Março apresenta competência Junho/2026; outras apresentam apenas Dezembro ou competência vazia. Ano não pode ser inferido com segurança.
- Alguns rótulos de sábados/domingos não correspondem ao mês/ano declarado. Calendário recalculado com `datetime` e `calendar` em vez de copiar rótulos.
- Há recessos de fim de ano e feriados sem classificação. São configuráveis por local e por data completa.
- Matrícula, e-mail, senha, jornada contratual, início/fim do vínculo, coordenadas, raio e precisão não estão disponíveis. Cadastro ou confirmação pelo gestor é obrigatório.
- As colunas de extras foram substituídas por total e saldo informativo. A versão não aprova horas extras de estagiário automaticamente.
- Assinatura continua disponível como documento para baixar e assinar; a cópia enviada não é validada criptograficamente.

## Correspondência para o sistema

| Planilha | Sistema |
| --- | --- |
| Empregador / CNPJ | Instituição |
| Endereço | Instituição e local autorizado |
| Empregado / função / setor | Estagiário ou bolsista |
| Competência | Ano e mês explícitos |
| Entrada / almoço / retorno / saída | Batidas sequenciais com horário do servidor |
| Feriado / recesso | Calendário nacional fixo e datas configuráveis |
| Extras | Saldo informativo, sem aprovação automática |
| Assinatura | PDF/Excel, fechamento e arquivo assinado privado |
| Informação ausente na planilha | Latitude, longitude, precisão e distância em cada batida |
