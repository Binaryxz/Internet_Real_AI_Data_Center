# Binário pronto do colibri (reserva)

`qwen36` é o motor do [colibri](https://github.com/JustVugg/colibri) (Apache-2.0), compilado do commit
`2a89b1db88c2dac71d365c11385522da45e2e3b3` com:

```bash
make -C c qwen36 ARCH=x86-64-v3 EXTRA_LDFLAGS=-static
```

Estático e portátil (x86-64-v3: AVX2 + FMA). O `motor.py` prefere compilar no próprio nó (`-march=native`,
mais rápido); este binário só entra quando o nó não tem compilador. Licença e avisos: `COLIBRI-LICENSE`,
`COLIBRI-NOTICE`.
