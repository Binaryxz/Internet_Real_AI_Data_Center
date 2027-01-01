# Plataforma inteira numa imagem

Console, Polímata, API Abliterated e motor dos modelos na porta 8080. Tudo que muda fica no volume `/appdata`.

```bash
docker compose -f deploy/docker/compose.yml up -d --build
```

| Variável | Para quê |
|---|---|
| `ABLIT_ADMIN_KEY_SHA256`, `BAIOS_API_KEYS` | chaves de administração, só como hash sha256 |
| `ABLIT_COOKIE_SECURE=0` | só para abrir por `http://` na sua máquina |
| `BX_PAPEL=motor`, `BX_MODELOS=<id>`, `BX_MOTOR_TOKEN_SHA256=<hash>` | máquina dedicada a um modelo (ids em `deploy/orbit/models.json`) |
| `BX_ESPERA_COPIA=120` | volume vazio: minutos esperando a cópia de segurança voltar; ligue só com `copia.yml` ativo |

**Um modelo por máquina.** No site, `PUT /admin/motores` com `{"motores": {"<id>": {"url": "https://…", "token": "…"}}}`. O modelo
sai da memória do site e os pedidos vão para a máquina dele; os textos passam por HTTPS e ela não guarda nada. Sem isso, o
próprio site serve os modelos que couberem na memória.

**Persistência.** O volume aguenta reinício, queda e troca da imagem (`testa.sh` prova isso a cada publicação). Trocar de
*máquina* é outra coisa: precisa da cópia de hora em hora (`.github/workflows/copia.yml`, segredo `BACKUP_SEGREDO`) ou do
volume replicado da Flux (`g:/appdata` com 3 instâncias).

No primeiro início a máquina baixa os modelos e compila o motor, o que leva de minutos a uma hora; o site já abre antes.
