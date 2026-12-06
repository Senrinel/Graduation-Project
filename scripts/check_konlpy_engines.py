"""
檢查 Okt、Komoran、Kkma（需 JDK）與 Mecab-ko（mecab-python3 + mecab-ko-dic，失敗才退回 konlpy.tag.Mecab）
能否初始化，並印出同一句測試文字的斷詞結果與耗時。未安裝的引擎會標示後略過。

    python scripts/check_konlpy_engines.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TEST_SENTENCE = "오늘 날씨가 정말 좋네요"

# (顯示名稱, konlpy.tag 內的類別名稱)
JAVA_ENGINES = [
    ("Okt", "Okt"),
    ("Komoran", "Komoran"),
    ("Kkma", "Kkma"),
]


def check_java_engines() -> dict:
    """檢查 Okt、Komoran、Kkma。"""
    results = {}
    try:
        import konlpy.tag as konlpy_tag
    except ImportError as e:
        print(f"[錯誤] 無法匯入 konlpy：{e}")
        print("       請先執行: pip install konlpy JPype1")
        return results

    for name, cls_name in JAVA_ENGINES:
        try:
            cls = getattr(konlpy_tag, cls_name)
            t0 = time.time()
            tagger = cls()
            init_s = time.time() - t0

            t0 = time.time()
            morphs = tagger.morphs(TEST_SENTENCE)
            pos = tagger.pos(TEST_SENTENCE)
            run_s = time.time() - t0

            print(f"[OK] {name}: 初始化 {init_s:.2f}s，斷詞 {run_s*1000:.1f}ms")
            print(f"     morphs = {morphs}")
            print(f"     pos    = {pos}")
            results[name] = {"available": True, "init_s": init_s, "run_s": run_s}
        except Exception as e:
            print(f"[失敗] {name}: {type(e).__name__}: {e}")
            results[name] = {"available": False, "error": str(e)}
    return results


def check_mecab() -> dict:
    """先試 mecab-python3 + mecab-ko-dic，再試 konlpy.tag.Mecab（需另外編譯 mecab 與字典）。"""
    try:
        import mecab_ko_dic
        import MeCab as _NativeMeCab

        t0 = time.time()
        tagger = _NativeMeCab.Tagger(mecab_ko_dic.MECAB_ARGS)
        init_s = time.time() - t0
        t0 = time.time()
        node = tagger.parseToNode(TEST_SENTENCE)
        pos = []
        while node:
            if node.surface:
                pos.append((node.surface, node.feature.split(",")[0]))
            node = node.next
        morphs = [w for w, _ in pos]
        run_s = time.time() - t0
        print(f"[OK] Mecab-ko（mecab-python3 + mecab-ko-dic）: 初始化 {init_s:.3f}s，斷詞 {run_s*1000:.2f}ms")
        print(f"     morphs = {morphs}")
        print(f"     pos    = {pos}")
        return {"available": True, "backend": "mecab-python3", "init_s": init_s, "run_s": run_s}
    except (ImportError, ModuleNotFoundError):
        pass
    except Exception as e:
        print(f"[失敗] mecab-python3 已安裝但執行失敗: {type(e).__name__}: {e}")

    try:
        from konlpy.tag import Mecab
    except ImportError:
        print("[未安裝] Mecab-ko：未安裝可用套件。")
        print("         建議執行: pip install mecab-python3 mecab-ko-dic")
        return {"available": False}

    try:
        t0 = time.time()
        tagger = Mecab()
        init_s = time.time() - t0
        t0 = time.time()
        morphs = tagger.morphs(TEST_SENTENCE)
        pos = tagger.pos(TEST_SENTENCE)
        run_s = time.time() - t0
        print(f"[OK] Mecab-ko（konlpy.tag.Mecab）: 初始化 {init_s:.2f}s，斷詞 {run_s*1000:.1f}ms")
        print(f"     morphs = {morphs}")
        print(f"     pos    = {pos}")
        return {"available": True, "backend": "konlpy.tag.Mecab", "init_s": init_s, "run_s": run_s}
    except Exception as e:
        print("[未安裝] Mecab-ko：底層 mecab 執行檔／字典尚未編譯安裝完成。")
        print(f"         （konlpy 回報：{type(e).__name__}: {e}）")
        print("         建議安裝預編譯套件: pip install mecab-python3 mecab-ko-dic")
        return {"available": False, "error": str(e)}


def main() -> None:
    print(f"測試句：「{TEST_SENTENCE}」\n")
    print("=== Java 引擎（Okt / Komoran / Kkma）===")
    java_results = check_java_engines()

    print("\n=== Mecab-ko（獨立編譯安裝）===")
    mecab_result = check_mecab()

    print("\n=== 總結 ===")
    available = [name for name, r in java_results.items() if r.get("available")]
    available += ["Mecab-ko"] if mecab_result.get("available") else []
    print(f"可用引擎（{len(available)}/5）: {', '.join(available) if available else '無'}")


if __name__ == "__main__":
    main()
