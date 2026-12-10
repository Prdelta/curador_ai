"""Pruebas del embedder (prefijos e5 y fallback offline)."""

from __future__ import annotations

import numpy as np

from app.rag.embeddings import Embedder


def test_fallback_sin_modelo_es_determinista():
    emb = Embedder("modelo_que_no_existe_para_forzar_fallback")
    assert emb.backend == "hash-fallback"
    a = emb.embed(["humedad relativa papel"])
    b = emb.embed(["humedad relativa papel"])
    assert a.shape == (1, emb.dim)
    assert np.allclose(a, b)


def test_prefijos_e5_solo_con_backend_semantico():
    emb = Embedder("modelo_que_no_existe_para_forzar_fallback")
    # Fallback: sin prefijos (no deben contaminar el hash)
    assert emb._con_prefijo(["texto"], "query") == ["texto"]

    # Simular que el modelo semántico cargó
    emb.backend = "sentence-transformers"
    emb.model_name = "intfloat/multilingual-e5-small"
    assert emb._con_prefijo(["texto"], "query") == ["query: texto"]
    assert emb._con_prefijo(["texto"], "passage") == ["passage: texto"]


def test_embed_vacio():
    emb = Embedder("modelo_que_no_existe_para_forzar_fallback")
    assert emb.embed([]).shape == (0, emb.dim)
