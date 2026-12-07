# Cofre de credenciais

`credenciais.enc` guarda as chaves do projeto **criptografadas** (AES-256, PBKDF2 com 600 mil iterações).
Sem a senha o arquivo é ilegível, mesmo com o repositório público. A senha **não** está no git:
fica com o dono, no gerenciador de senhas dele.

Ler (pede a senha):

```bash
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in secrets/credenciais.enc
```

Atualizar (depois de editar a cópia em claro **fora do repositório**):

```bash
openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -in /caminho/fora/do/repo/credenciais.env -out secrets/credenciais.enc
```

Regras:
- Nunca commitar a versão em claro (`*.env` está no `.gitignore`).
- Uma IA que for usar o cofre pede a senha ao dono; não guarda a senha em arquivo do repositório.
- Se a senha vazar: troque as chaves que estão aqui (veja `docs/HANDOFF.md`, seção 5) e gere um cofre novo com outra senha.
