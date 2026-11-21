"""Configuracao comum dos testes do ml/."""

import os

# Antes de qualquer import de torch/numpy: com varios pools OpenMP o processo abortava na
# saida (libc++abi recursive_mutex, exit 134) depois de todos os testes passarem.
os.environ.setdefault("OMP_NUM_THREADS", "1")
