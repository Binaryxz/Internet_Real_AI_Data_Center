# Cópia de segurança do Binary AI OS

**Não apague a release `copias` deste repositório.** Liga sozinho quando existir o segredo `BACKUP_SEGREDO` em Settings > Secrets and variables > Actions (`.github/workflows/copia.yml`).

A cada hora o GitHub baixa os dados do servidor (contas, saldos, chaves em hash, configurações e dados do Polímata), já criptografados, e guarda na release `copias`. Ficam as últimas 48 cópias e uma por dia dos últimos 14 dias.

Se a Flux mudar o app de máquina e o disco vier vazio, a execução seguinte devolve a última cópia sozinha.

- **Copiar agora:** Actions > Cópia de segurança > Run workflow.
- **Voltar no tempo:** o mesmo botão, com `ultima` ou o nome de uma cópia no campo.
- **Falhou:** o GitHub manda e-mail. Quase sempre é o site fora do ar.
- **Não entram:** modelos (o servidor baixa de novo), texto das tarefas longas e arquivos acima de 20 MB.

O segredo `BACKUP_SEGREDO` abre todas as cópias. Guarde uma via dele fora do GitHub: sem ele, não há como recuperar nada.
