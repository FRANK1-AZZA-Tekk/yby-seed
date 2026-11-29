# Fluxo de voz offline (Whisper e Piper)

A interface de voz do terminal funciona no modo push-to-talk com `yby listen` ou com a opção `--voice` no `yby ask`.

A transcrição de fala para texto usa Whisper rodando na máquina local e a resposta falada é sintetizada pelo Piper TTS. Caso as dependências de áudio não estejam instaladas, o fluxo em texto continua operando normalmente com um aviso claro.
