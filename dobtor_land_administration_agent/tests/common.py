# -*- coding: utf-8 -*-
import contextlib
import re
from unittest.mock import patch

from ..models import land_terms


@contextlib.contextmanager
def without_land_terms(env):
    """暫時關掉視圖與欄位的用語替換，用來確認「沒有原生用語」的檢查真的抓得到東西。"""
    env.registry.clear_cache('templates')
    try:
        with patch.object(land_terms, 'EXCLUDED_MODELS', re.compile('')):
            yield
    finally:
        env.registry.clear_cache('templates')
