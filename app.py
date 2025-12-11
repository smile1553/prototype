import os
import json
import random
import re
import requests
import secrets
import time
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
from flask import Flask, render_template, jsonify, request
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, template_folder='.', static_folder='.')

# ================= CONFIGURATION =================
# 請將 API KEYS 放在 config.json
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')

def load_config(path):
    """讀取 config.json，若不存在則回傳空設定"""
    if not os.path.exists(path):
        return {}
    with open(path, 'r', encoding='utf-8') as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            print("config.json 解析失敗，請確認格式為合法 JSON")
            return {}

config = load_config(CONFIG_PATH)
TMDB_API_KEY = config.get("TMDB_API_KEY", "YOUR_TMDB_API_KEY")      # 必填：用於抓電影
LOCAL_LLM_BASE_URL = config.get("LOCAL_LLM_BASE_URL", "")
LOCAL_LLM_MODEL = config.get("LOCAL_LLM_MODEL", "")
STEAM_LANGUAGE = config.get("STEAM_LANGUAGE", "zh-TW")
STEAM_COUNTRY = config.get("STEAM_COUNTRY", "TW")
TMDB_LANGUAGE = config.get("TMDB_LANGUAGE", "zh-TW")
TMDB_REGION = config.get("TMDB_REGION", "TW")
TRAKT_CLIENT_ID = config.get("TRAKT_CLIENT_ID", "")
JUSTWATCH_COUNTRY = (config.get("JUSTWATCH_COUNTRY") or "TW").lower()
HOT_CACHE_TTL = int(config.get("HOT_CACHE_TTL", 1800))
HOT_CACHE_LIMIT = int(config.get("HOT_CACHE_LIMIT", 60))
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"
TMDB_FETCH_PAGES = 3
MAX_CONCURRENT_REQUESTS = 4
TMDB_SEARCH_ENDPOINT = {
    "movie": "/search/movie",
    "tv": "/search/tv"
}
TMDB_GENRE_IDS = {
    "movie": {
        "家庭": 10751, "family": 10751,
        "科幻": 878, "science fiction": 878, "sci-fi": 878, "科幻動作": 878,
        "恐怖": 27, "horror": 27,
        "愛情": 10749, "romance": 10749,
        "懸疑": 9648, "mystery": 9648, "驚悚": 53, "thriller": 53,
        "劇情": 18, "drama": 18,
        "動作": 28, "action": 28
    },
    "tv": {
        "家庭": 10751, "family": 10751,
        "科幻": 10765, "science fiction": 10765, "sci-fi": 10765, "奇幻": 10765,
        "恐怖": 9648, "懸疑": 9648, "mystery": 9648,
        "愛情": 10766, "romance": 10766,
        "劇情": 18, "drama": 18,
        "動作": 10759, "action": 10759,
        "冒險": 10759, "奇幻冒險": 10765
    }
}
def _build_genre_lookup():
    lookup = {}
    for content_type, mapping in TMDB_GENRE_IDS.items():
        reverse = {}
        for name, gid in mapping.items():
            if not isinstance(gid, int):
                continue
            reverse.setdefault(gid, name)
        lookup[content_type] = reverse
    return lookup

TMDB_GENRE_LOOKUP = _build_genre_lookup()
STEAM_FEATURED_URL = "https://store.steampowered.com/api/featuredcategories/"
STEAM_APP_DETAILS_URL = "https://store.steampowered.com/api/appdetails"
STEAM_REVIEWS_URL = "https://store.steampowered.com/appreviews"
USER_PREF_PATH = os.path.join(os.path.dirname(__file__), 'user_preferences.json')
USER_ACCOUNT_PATH = os.path.join(os.path.dirname(__file__), 'users.json')
HOT_CACHE_PATH = os.path.join(os.path.dirname(__file__), 'hot_cache.json')
TRAKT_API_URL = "https://api.trakt.tv"
JUSTWATCH_API_BASE = "https://apis.justwatch.com/content/titles"
MAX_SEEN_HISTORY = 200

LOCAL_LLM_ENABLED = bool(LOCAL_LLM_BASE_URL and LOCAL_LLM_MODEL)
SENTENCE_SPLIT_RE = re.compile(r'[。！？!?…\n\r]+')
CLAUSE_SPLIT_RE = re.compile(r'[，,；;、]')
SUMMARY_KEYWORDS = ["面臨", "對抗", "為了", "卻", "但", "然而", "必須", "試圖", "展開", "開始", "追尋", "拯救", "找回", "揭開", "陷入", "危機", "挑戰"]
AUTH_TOKENS = {}
CATEGORY_GENRE_ALIASES = {
    "movie": {
        "家庭": ["家庭", "family"],
        "家庭溫馨": ["家庭", "family", "兒童"],
        "科幻": ["科幻", "科幻動作", "science fiction", "sci-fi"],
        "科幻動作": ["科幻", "動作", "science fiction", "sci-fi", "action"],
        "動作": ["動作", "action"],
        "恐怖": ["恐怖", "驚悚", "懸疑", "horror", "thriller"],
        "恐怖驚悚": ["恐怖", "驚悚", "懸疑", "horror", "thriller"],
        "浪漫愛情": ["愛情", "romance"],
        "愛情": ["愛情", "romance"],
        "燒腦懸疑": ["懸疑", "推理", "mystery", "thriller"],
        "懸疑": ["懸疑", "推理", "mystery"],
        "劇情": ["劇情", "drama"],
        "劇情精選": ["劇情", "drama"]
    },
    "tv": {
        "家庭": ["家庭", "family"],
        "科幻": ["科幻", "奇幻", "science fiction", "fantasy"],
        "恐怖": ["恐怖", "懸疑", "驚悚", "horror", "thriller"],
        "浪漫愛情": ["愛情", "romance", "肥皂劇"],
        "燒腦懸疑": ["懸疑", "推理", "mystery", "crime"],
        "劇情": ["劇情", "drama", "犯罪"]
    },
    "game": {
        "rpg": ["rpg", "role-playing", "角色扮演"],
        "rpg (角色扮演)": ["rpg", "role-playing", "角色扮演"],
        "角色扮演": ["rpg", "role-playing", "角色扮演"],
        "action": ["action", "動作", "射擊", "fps"],
        "fps (射擊)": ["action", "射擊", "fps"],
        "adventure": ["adventure", "動作冒險"],
        "動作冒險": ["adventure", "動作冒險"],
        "strategy": ["strategy", "模擬", "策略"],
        "策略模擬": ["strategy", "模擬", "策略"],
        "horror": ["horror", "恐怖", "survival"],
        "恐怖生存": ["horror", "恐怖", "survival"]
    }
}
ADULT_KEYWORDS = [
    "成人", "情色", "色情", "裸露", "限制級", "18禁", "情慾", "艷舞", "誘惑", "hentai",
    "erotic", "sensual", "porn", "nude", "naked", "playboy", "情色片", "性愛", "AV", "A片"
]

# ================= USER PREFERENCES & RECOMMENDATION =================

def _seed_user_profiles():
    """如果沒有歷史資料，建立幾個示範使用者供協同過濾使用"""
    return {
        "cinephile_tw": {
            "genre_counts": {"劇情": 5, "科幻": 3, "驚悚": 2, "愛情": 1},
            "liked_items": {"movie": [27205, 603692], "tv": [1399], "game": []}
        },
        "rpg_collector": {
            "genre_counts": {"RPG": 6, "動作": 4, "奇幻": 3},
            "liked_items": {"movie": [], "tv": [], "game": [1245620, 1091500]}
        },
        "horror_buff": {
            "genre_counts": {"恐怖": 5, "懸疑": 3, "求生": 2},
            "liked_items": {"movie": [4232], "tv": [60574], "game": [1196590]}
        }
    }


def load_user_preferences(path):
    if not os.path.exists(path):
        data = _seed_user_profiles()
        save_user_preferences(data)
        return data
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("user preference file should be dict")
            return data
    except Exception as exc:
        print(f"無法讀取使用者偏好檔案，使用預設值: {exc}")
        data = _seed_user_profiles()
        save_user_preferences(data)
        return data


def save_user_preferences(data):
    with open(USER_PREF_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


USER_PREFERENCES = load_user_preferences(USER_PREF_PATH)

def _empty_hot_entry():
    return {"items": [], "updated": 0}


def load_hot_cache(path):
    if not os.path.exists(path):
        return {"movie": _empty_hot_entry(), "tv": _empty_hot_entry(), "game": _empty_hot_entry()}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, dict):
                for key in ("movie", "tv", "game"):
                    if key not in data or not isinstance(data[key], dict):
                        data[key] = _empty_hot_entry()
                return data
    except Exception as exc:
        print(f"無法讀取熱門快取: {exc}")
    return {"movie": _empty_hot_entry(), "tv": _empty_hot_entry(), "game": _empty_hot_entry()}


def save_hot_cache(data):
    try:
        with open(HOT_CACHE_PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"儲存熱門快取失敗: {exc}")


HOT_CACHE = load_hot_cache(HOT_CACHE_PATH)
def load_user_accounts(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, dict):
                cleaned = {}
                for user, record in data.items():
                    if isinstance(record, dict) and 'password' in record:
                        cleaned[user] = record
                    elif isinstance(record, str):
                        cleaned[user] = {"password": record}
                    else:
                        print(f"忽略無效的帳號資料: {user}")
                return cleaned
    except Exception as exc:
        print(f"無法讀取帳號檔案: {exc}")
    return {}


def save_user_accounts(data):
    with open(USER_ACCOUNT_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


USER_ACCOUNTS = load_user_accounts(USER_ACCOUNT_PATH)


def _ensure_profile_structure(profile):
    profile.setdefault('genre_counts', {})
    profile.setdefault('liked_items', {"movie": [], "tv": [], "game": []})
    profile.setdefault('seen_items', {"movie": [], "tv": [], "game": []})
    for key in ("movie", "tv", "game"):
        profile['liked_items'].setdefault(key, [])
        profile['seen_items'].setdefault(key, [])
    return profile


def get_user_profile(user_id):
    if not user_id:
        return None
    profile = USER_PREFERENCES.get(user_id)
    if profile is None:
        profile = _ensure_profile_structure({})
        USER_PREFERENCES[user_id] = profile
    else:
        profile = _ensure_profile_structure(profile)
    return profile


def _normalize_genres(genres):
    if isinstance(genres, str):
        genres = [g.strip() for g in genres.split(',') if g.strip()]
    return genres or []


def record_user_preference(user_id, item_id, item_type, genres=None):
    profile = get_user_profile(user_id)
    if profile is None:
        return
    item_type = item_type if item_type in ("movie", "tv", "game") else 'movie'
    liked_list = profile['liked_items'].setdefault(item_type, [])
    if item_id and item_id not in liked_list:
        liked_list.append(item_id)
    for genre in _normalize_genres(genres):
        profile['genre_counts'][genre] = profile['genre_counts'].get(genre, 0) + 1
    save_user_preferences(USER_PREFERENCES)


def remove_user_preference(user_id, item_id, item_type, genres=None):
    profile = get_user_profile(user_id)
    if profile is None:
        return
    item_type = item_type if item_type in ("movie", "tv", "game") else 'movie'
    liked_list = profile['liked_items'].setdefault(item_type, [])
    if item_id in liked_list:
        liked_list.remove(item_id)
    for genre in _normalize_genres(genres):
        if genre in profile['genre_counts']:
            profile['genre_counts'][genre] = max(0, profile['genre_counts'][genre] - 1)
            if profile['genre_counts'][genre] == 0:
                profile['genre_counts'].pop(genre, None)
    save_user_preferences(USER_PREFERENCES)


def _is_valid_user(user_id):
    return bool(user_id) and user_id != 'guest'


def get_seen_ids(user_id, item_type):
    if not _is_valid_user(user_id):
        return set()
    profile = get_user_profile(user_id)
    if not profile:
        return set()
    seen = profile.get('seen_items', {}).get(item_type, [])
    return set(seen)


def mark_items_seen(user_id, item_type, item_ids):
    if not _is_valid_user(user_id):
        return
    profile = get_user_profile(user_id)
    if profile is None:
        return
    seen_map = profile.setdefault('seen_items', {})
    seen_list = seen_map.setdefault(item_type, [])
    for item_id in item_ids:
        if item_id and item_id not in seen_list:
            seen_list.append(item_id)
    if len(seen_list) > MAX_SEEN_HISTORY:
        seen_map[item_type] = seen_list[-MAX_SEEN_HISTORY:]
    save_user_preferences(USER_PREFERENCES)


def filter_seen_cards(cards, user_id, item_type):
    if not _is_valid_user(user_id):
        return cards
    seen_ids = get_seen_ids(user_id, item_type)
    if not seen_ids:
        return cards
    filtered = [card for card in cards if card.get('id') not in seen_ids]
    return filtered if filtered else cards


def _normalize_token(value):
    return (value or '').strip().lower()


def _genre_aliases(content_type, genre_label):
    normalized = _normalize_token(genre_label)
    if not normalized:
        return []
    table = CATEGORY_GENRE_ALIASES.get(content_type, {})
    aliases = table.get(normalized)
    tokens = [normalized]
    if aliases:
        tokens.extend(_normalize_token(item) for item in aliases)
    return [token for token in tokens if token]


def _normalize_genre_list(genres):
    normalized = []
    for item in genres or []:
        token = _normalize_token(item)
        if token:
            normalized.append(token)
    return normalized


def is_adult_content(card):
    text_parts = [
        card.get('title', ''),
        card.get('desc', ''),
        card.get('summary', '')
    ]
    text = ' '.join(part for part in text_parts if part)
    lower_text = text.lower()
    for keyword in ADULT_KEYWORDS:
        token = keyword.lower()
        if token in lower_text:
            return True
    return False


def sanitize_username(username):
    return re.sub(r'[^a-z0-9_]+', '', (username or '').strip().lower())


def validate_token(user_id):
    token = request.headers.get('X-Auth-Token')
    if not token or AUTH_TOKENS.get(token) != user_id:
        return None
    return token


def get_user_profile_summary(user_id):
    profile = USER_PREFERENCES.get(user_id)
    if not profile:
        return {
            "user_id": user_id,
            "genre_counts": {},
            "liked_counts": {"movie": 0, "tv": 0, "game": 0}
        }
    genre_counts = profile.get('genre_counts', {})
    sorted_genres = sorted(genre_counts.items(), key=lambda x: x[1], reverse=True)
    liked = profile.get('liked_items', {})
    liked_counts = {
        "movie": len(liked.get('movie', [])),
        "tv": len(liked.get('tv', [])),
        "game": len(liked.get('game', []))
    }
    return {
        "user_id": user_id,
        "genre_counts": sorted_genres,
        "liked_counts": liked_counts
    }


def _cosine_similarity(counts_a, counts_b):
    if not counts_a or not counts_b:
        return 0.0
    keys = list(set(counts_a.keys()) | set(counts_b.keys()))
    vec_a = np.array([counts_a.get(k, 0) for k in keys], dtype=float)
    vec_b = np.array([counts_b.get(k, 0) for k in keys], dtype=float)
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))


def get_similar_users(user_id, top_k=3):
    target = USER_PREFERENCES.get(user_id)
    if not target:
        return []
    similarities = []
    for other_id, profile in USER_PREFERENCES.items():
        if other_id == user_id:
            continue
        sim = _cosine_similarity(target.get('genre_counts', {}), profile.get('genre_counts', {}))
        if sim > 0:
            similarities.append((other_id, sim))
    similarities.sort(key=lambda x: x[1], reverse=True)
    return similarities[:top_k]


def _base_score_from_card(card):
    ratings = card.get('ratings', {}) or {}
    base = card.get('heat_score', 0) or 0
    average = ratings.get('average') or ratings.get('score') or 0
    popularity = ratings.get('popularity') or ratings.get('total') or 0
    base += float(average) * 120
    base += float(popularity) * 2
    return base


def recommend_from_candidates(candidates, user_id, content_type, limit):
    if not candidates:
        return []
    if not user_id or user_id not in USER_PREFERENCES:
        return candidates[:limit]
    profile = get_user_profile(user_id)
    liked_ids = set(profile['liked_items'].get(content_type, []))
    similar_users = get_similar_users(user_id)
    scored = []
    for card in candidates:
        cid = card.get('id')
        if cid in liked_ids:
            continue
        score = _base_score_from_card(card)
        for genre in card.get('genres', []):
            score += profile['genre_counts'].get(genre, 0) * 150
        for other_id, sim in similar_users:
            other_profile = USER_PREFERENCES.get(other_id, {})
            other_counts = other_profile.get('genre_counts', {})
            genre_boost = sum(other_counts.get(g, 0) for g in card.get('genres', []))
            liked_boost = 0
            if cid in set(other_profile.get('liked_items', {}).get(content_type, [])):
                liked_boost = 500
            score += (genre_boost * 40 + liked_boost) * sim
        scored.append((score, card))
    scored.sort(key=lambda x: x[0], reverse=True)
    ordered = [card for _, card in scored]
    if not ordered:
        return candidates[:limit]
    return ordered[:limit]

# ================= AI ENGINE (本地與模擬) =================


def local_llm_generate(prompt, max_tokens=400):
    if not LOCAL_LLM_ENABLED:
        return None
    base = LOCAL_LLM_BASE_URL.rstrip('/')
    payload = {
        "model": LOCAL_LLM_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.4,
            "num_predict": max_tokens
        }
    }
    try:
        response = requests.post(f"{base}/api/generate", json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        text = data.get('response') or data.get('choices', [{}])[0].get('text')
        if text:
            return text.strip()
    except Exception as exc:
        print(f"Local LLM 失敗: {exc}")
    return None

def _shrink_sentence(sentence, limit=50):
    sentence = sentence.strip()
    if len(sentence) <= limit:
        return sentence
    keep = []
    length = 0
    for clause in CLAUSE_SPLIT_RE.split(sentence):
        clause = clause.strip()
        if not clause:
            continue
        if length + len(clause) >= limit:
            break
        keep.append(clause)
        length += len(clause)
    if keep:
        return '，'.join(keep) + "..."
    return sentence[:limit].rstrip('，、。 ,') + "..."


def _extract_clauses(text, max_sentences=6):
    clauses = []
    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text) if s.strip()]
    for s_idx, sentence in enumerate(sentences[:max_sentences]):
        parts = [p.strip() for p in CLAUSE_SPLIT_RE.split(sentence) if p.strip()]
        if not parts:
            parts = [sentence.strip()]
        for c_idx, clause in enumerate(parts):
            clauses.append((s_idx, c_idx, clause))
    return clauses


def _heuristic_summary(text, meta=None):
    meta = meta or {}
    text = (text or '').strip()
    if not text:
        title = meta.get('title')
        return f"{title}的故事亮點。" if title else ""

    title_tokens = []
    if meta.get('title'):
        title_tokens = [tok for tok in re.split(r'\s+', meta['title']) if tok]

    clauses = _extract_clauses(text)
    if not clauses:
        fallback = _shrink_sentence(text[:80], 60)
        return fallback + ('。' if not fallback.endswith('。') else '')

    scored = []
    for s_idx, c_idx, clause in clauses:
        clean_clause = clause.replace('\n', '').strip("，。！？ ")
        if not clean_clause or len(clean_clause) < 4:
            continue
        score = 1.5 / (s_idx + 1) - (c_idx * 0.05)
        if any(keyword in clean_clause for keyword in SUMMARY_KEYWORDS):
            score += 1.2
        clause_len = len(clean_clause)
        if 12 <= clause_len <= 40:
            score += 0.8
        elif clause_len > 80:
            score -= 0.6
        lowered = clean_clause.lower()
        if any(token.lower() in lowered for token in title_tokens):
            score += 0.3
        scored.append((score, s_idx, c_idx, clean_clause))

    if not scored:
        candidate = _shrink_sentence(clauses[0][2], 60)
        return candidate + ('。' if not candidate.endswith('。') else '')

    top = sorted(scored, key=lambda item: (-item[0], item[1], item[2]))[:3]
    unique = []
    seen_sentences = set()
    for entry in top:
        _, s_idx, _, clause = entry
        if s_idx in seen_sentences:
            continue
        seen_sentences.add(s_idx)
        unique.append(clause)
        if len(unique) >= 2:
            break

    if not unique:
        unique = [top[0][3]]

    condensed = [_shrink_sentence(clause, 55) for clause in unique]
    summary_core = '；'.join(condensed)
    if len(summary_core) > 120:
        summary_core = summary_core[:120].rstrip('；，、。 ,') + "..."
    if not summary_core.endswith('。'):
        summary_core += '。'
    return summary_core


def ai_generate_summary(text, meta=None):
    """暫時停用 AI 摘要"""
    return "努力開發中..."

def ai_analyze_sentiment(reviews_text):
    """
    對應圖片 [評論情緒分析]：判斷正/中/負，並萃取優缺點
    """
    reviews_text = (reviews_text or '').strip()
    if LOCAL_LLM_ENABLED and reviews_text:
        local_prompt = (
            "請閱讀以下評論內容，輸出 JSON (無其他文字)。\n"
            "欄位：pos_ratio, neu_ratio, neg_ratio，單位為百分比整數且總和100；"
            "pros (2-3 個中文短語)；cons (2-3 個中文短語)。\n"
            f"評論內容：\n{reviews_text}"
        )
        content = local_llm_generate(local_prompt, max_tokens=220)
        if content:
            try:
                result = json.loads(content)
            except json.JSONDecodeError:
                result = None
            if result:
                pos = int(result.get('pos_ratio', 60))
                neu = int(result.get('neu_ratio', 20))
                neg = int(result.get('neg_ratio', 20))
                total = pos + neu + neg
                if total != 100 and total > 0:
                    pos = int(pos * 100 / total)
                    neu = int(neu * 100 / total)
                    neg = max(0, 100 - pos - neu)
                return {
                    "pos_ratio": pos,
                    "neu_ratio": neu,
                    "neg_ratio": neg,
                    "pros": result.get('pros', []) or ["優點描述"],
                    "cons": result.get('cons', []) or ["缺點描述"]
                }
    return {
        "pos_ratio": random.randint(60, 95),
        "neu_ratio": random.randint(5, 20),
        "neg_ratio": random.randint(0, 15),
        "pros": ["視覺效果震撼", "劇情深度足夠", "角色刻畫生動"],
        "cons": ["節奏稍慢", "部分對話冗長"]
    }

def calculate_freshness(release_date, popularity):
    """
    對應圖片 [新鮮度推薦]：結合趨勢與爆款檢測
    """
    # 這裡可以寫更複雜的演算法，目前簡單回傳熱度分
    return round(popularity * 10) 

# ================= DATA FETCHERS =================

def tmdb_get(endpoint, params=None):
    if TMDB_API_KEY == "YOUR_TMDB_API_KEY":
        return {}
    params = params or {}
    payload = {
        "api_key": TMDB_API_KEY,
        "language": TMDB_LANGUAGE,
        **params
    }
    try:
        url = f"{TMDB_BASE_URL}{endpoint}"
        response = requests.get(url, params=payload, timeout=10)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        print(f"Error calling TMDb {endpoint}: {exc}")
        return {}

def resolve_tmdb_genre_id(content_type, genre_label):
    if not genre_label:
        return None
    table = TMDB_GENRE_IDS.get(content_type, {})
    key = (genre_label or '').strip().lower()
    return table.get(key)


def _sentiment_from_rating(score, vote_count=0):
    if not score:
        return ai_analyze_sentiment("")
    pos_ratio = min(95, max(35, int(score * 10)))
    neg_ratio = max(2, int((10 - score) * 4))
    neu_ratio = max(0, 100 - pos_ratio - neg_ratio)
    return {
        "pos_ratio": pos_ratio,
        "neu_ratio": neu_ratio,
        "neg_ratio": neg_ratio,
        "pros": [f"TMDb 平均 {score:.1f}/10", f"{vote_count} 位觀眾評分"],
        "cons": ["評價取自 TMDb 社群", "可再串接 LLM 分析以獲得更細節的優缺點"]
    }


def _tmdb_review_snippets(review_block, limit=2):
    results = review_block.get('results', []) if isinstance(review_block, dict) else []
    snippets = []
    for review in results[:limit]:
        snippets.append({
            "author": review.get('author', 'TMDb User'),
            "content": (review.get('content') or '')[:400],
            "url": review.get('url')
        })
    return snippets


def build_tmdb_card(details, content_type="movie"):
    overview = details.get('overview') or '暫無介紹'
    genres = [g.get('name') for g in details.get('genres', []) if g.get('name')]
    vote_average = details.get('vote_average') or 0
    vote_count = details.get('vote_count') or 0
    popularity = details.get('popularity') or 0
    release_date = details.get('release_date') or details.get('first_air_date')
    runtime = details.get('runtime')
    if runtime is None:
        runtimes = details.get('episode_run_time') or []
        runtime = runtimes[0] if runtimes else None
    poster_path = details.get('poster_path') or details.get('backdrop_path')
    reviews_block = details.get('reviews', {})
    review_snippets = _tmdb_review_snippets(reviews_block)
    review_text = '\n'.join(snippet.get('content', '') for snippet in review_snippets if snippet.get('content'))
    if not review_text:
        review_text = overview
    sentiment = ai_analyze_sentiment(review_text)
    if not sentiment:
        sentiment = _sentiment_from_rating(vote_average, vote_count)
    title = details.get('title') or details.get('name') or '未知作品'
    summary_source = details.get('tagline') or overview
    card = {
        "id": details.get('id'),
        "type": content_type,
        "title": title,
        "img": f"{TMDB_IMAGE_BASE}{poster_path}" if poster_path else "",
        "match": f"{min(99, max(60, int(vote_average * 10)))}%",
        "desc": overview,
        "summary": ai_generate_summary(summary_source, {"title": title, "genres": genres}),
        "genres": genres,
        "heat_score": round(popularity * 10),
        "reviews": sentiment,
        "community_reviews": review_snippets,
        "ratings": {
            "average": vote_average,
            "count": vote_count,
            "popularity": popularity,
            "release_date": release_date,
            "runtime": runtime
        }
    }
    return card


def fallback_tmdb_items(content_type="movie"):
    sample = [
        {
            "id": 299534,
            "type": content_type,
            "title": "Avengers: Endgame",
            "img": "https://image.tmdb.org/t/p/w500/or06FN3Dka5tukK1e9sl16pB3iy.jpg",
            "match": "97%",
            "desc": "集合過去十年的英雄，為宇宙最後一戰做準備。",
            "summary": ai_generate_summary("復仇者集結，逆轉無限戰爭的絕境。", {"title": "Avengers: Endgame", "genres": ["動作", "科幻"]}),
            "genres": ["動作", "科幻"],
            "heat_score": 9200,
            "reviews": ai_analyze_sentiment("視覺壯觀，情感收束完整"),
            "community_reviews": [],
            "ratings": {"average": 8.3, "count": 25000, "popularity": 90, "release_date": "2019-04-24", "runtime": 181}
        },
        {
            "id": 337404,
            "type": content_type,
            "title": "Cruella",
            "img": "https://image.tmdb.org/t/p/w500/A0knvX7rlwTyZSKj8H5NiARb45.jpg",
            "match": "92%",
            "desc": "以反派女王庫伊拉為主角的時尚復仇劇。",
            "summary": ai_generate_summary("倫敦時尚圈的暗黑反攻戰。", {"title": "Cruella", "genres": ["劇情", "犯罪"]}),
            "genres": ["劇情", "犯罪"],
            "heat_score": 7400,
            "reviews": ai_analyze_sentiment("艾瑪史東氣場強大，時尚場景吸睛"),
            "community_reviews": [],
            "ratings": {"average": 7.4, "count": 8000, "popularity": 65, "release_date": "2021-05-26", "runtime": 134}
        },
        {
            "id": 913290,
            "type": content_type,
            "title": "Wonka",
            "img": "https://image.tmdb.org/t/p/w500/qhb1qOilapbapxWQn9jtRCMwXJF.jpg",
            "match": "90%",
            "desc": "年輕威利旺卡的夢想冒險與巧克力工廠起源。",
            "summary": ai_generate_summary("唱歌的巧克力天才勇闖食神聯盟。", {"title": "Wonka", "genres": ["家庭", "奇幻"]}),
            "genres": ["家庭", "奇幻"],
            "heat_score": 6800,
            "reviews": ai_analyze_sentiment("視覺童趣、配樂動聽"),
            "community_reviews": [],
            "ratings": {"average": 7.2, "count": 5000, "popularity": 70, "release_date": "2023-12-06", "runtime": 116}
        }
    ]
    return sample if content_type == 'movie' else []


def build_tmdb_brief_card(item, content_type="movie"):
    overview = item.get('overview') or '暫無介紹'
    poster_path = item.get('poster_path') or item.get('backdrop_path')
    vote_average = item.get('vote_average') or 0
    popularity = item.get('popularity') or 0
    genre_ids = item.get('genre_ids') or []
    genre_lookup = TMDB_GENRE_LOOKUP.get(content_type, {})
    genre_names = []
    for gid in genre_ids:
        name = genre_lookup.get(gid)
        if name and name not in genre_names:
            genre_names.append(name)
    card = {
        "id": item.get('id'),
        "type": content_type,
        "title": item.get('title') or item.get('name') or '未知作品',
        "img": f"{TMDB_IMAGE_BASE}{poster_path}" if poster_path else "",
        "match": f"{min(99, max(60, int(vote_average * 10)))}%" if vote_average else "",
        "desc": overview[:160] + ("..." if len(overview) > 160 else ""),
        "summary": "",
        "genres": genre_names,
        "heat_score": round(popularity * 10),
        "is_brief": True
    }
    return card


def fetch_tmdb_brief_items(content_type="movie", limit=12, genre=None, page=1):
    genre_id = resolve_tmdb_genre_id(content_type, genre)
    if genre_id:
        params = {
            "page": page,
            "sort_by": "popularity.desc",
            "include_adult": False,
            "with_genres": genre_id
        }
        if content_type == "movie":
            params["region"] = TMDB_REGION
        listing = tmdb_get(f"/discover/{content_type}", params)
    else:
        listing = tmdb_get(f"/{content_type}/popular", {"page": page, "region": TMDB_REGION})
    if not listing:
        return [], False
    raw_items = listing.get('results', []) or []
    cards = [build_tmdb_brief_card(item, content_type) for item in raw_items[:limit]]
    has_more = len(raw_items) >= limit
    return cards, has_more


def fetch_tmdb_detail_card(item_id, content_type="movie"):
    if not item_id:
        return None
    details = tmdb_get(
        f"/{content_type}/{item_id}",
        {"append_to_response": "reviews,credits"}
    )
    if not details:
        return None
    return build_tmdb_card(details, content_type)


def fetch_tmdb_cards_for_ids(ids, content_type="movie"):
    unique_ids = []
    seen_ids = set()
    for item_id in ids:
        if item_id and item_id not in seen_ids:
            seen_ids.add(item_id)
            unique_ids.append(item_id)
    if not unique_ids:
        return []
    cards = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
        futures = {executor.submit(fetch_tmdb_detail_card, item_id, content_type): item_id for item_id in unique_ids}
        for future in as_completed(futures):
            card = future.result()
            if card:
                cards.append(card)
    return cards


def fetch_tmdb_items(content_type="movie", limit=6, genre=None, start_page=1, max_pages=3):
    """從 TMDb 抓取電影或影集詳細資訊，可跨頁直到取得足夠卡片，必要時使用 genre 過濾"""
    genre_id = resolve_tmdb_genre_id(content_type, genre)
    cards = []
    page = max(1, start_page)
    pages_left = max_pages
    while len(cards) < limit and pages_left > 0:
        if genre_id:
            params = {
                "page": page,
                "sort_by": "popularity.desc",
                "include_adult": False,
                "with_genres": genre_id,
                "with_watch_monetization_types": "flatrate|rent|buy"
            }
            if content_type == "movie":
                params["region"] = TMDB_REGION
            listing = tmdb_get(f"/discover/{content_type}", params)
        else:
            listing = tmdb_get(
                f"/{content_type}/popular",
                {"page": page, "region": TMDB_REGION}
            )
        if not listing:
            break
        raw_items = listing.get('results', [])
        if not raw_items:
            break
        detail_ids = []
        for item in raw_items:
            if item.get('id'):
                detail_ids.append(item.get('id'))
            if len(detail_ids) >= limit:
                break
        if not detail_ids:
            break
        with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
            futures = {executor.submit(fetch_tmdb_detail_card, item_id, content_type): item_id for item_id in detail_ids}
            for future in as_completed(futures):
                card = future.result()
                if card:
                    cards.append(card)
                if len(cards) >= limit:
                    break
        page += 1
        pages_left -= 1
    if not cards:
        return fallback_tmdb_items(content_type)
    return cards


def search_tmdb_items(query, content_type="movie", limit=10):
    if not query:
        return []
    endpoint = TMDB_SEARCH_ENDPOINT.get(content_type, TMDB_SEARCH_ENDPOINT.get("movie"))
    params = {
        "query": query,
        "include_adult": False,
        "language": TMDB_LANGUAGE,
        "page": 1
    }
    listing = tmdb_get(endpoint, params)
    if not listing:
        return []
    results = listing.get('results', []) or []
    ids = []
    for item in results:
        if item.get('id'):
            ids.append(item.get('id'))
        if len(ids) >= limit:
            break
    if not ids:
        return []
    cards = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
        futures = {executor.submit(fetch_tmdb_detail_card, pid, content_type): pid for pid in ids}
        for future in as_completed(futures):
            card = future.result()
            if card:
                cards.append(card)
            if len(cards) >= limit:
                break
    return cards

# ================= HOT / TRENDING SOURCES =================

def _normalize_title_key(title):
    if not title:
        return None
    return re.sub(r'\s+', '', title).strip().lower() or None


def _title_year_key(title, year):
    title_key = _normalize_title_key(title)
    if not title_key:
        return None
    year_str = str(year) if year else ''
    return f"{title_key}_{year_str}"


def _extract_year_from_date(date_str):
    if not date_str:
        return None
    match = re.match(r'(\d{4})', str(date_str))
    if match:
        return int(match.group(1))
    return None


def fetch_trakt_trending(content_type="movie", limit=40):
    if not TRAKT_CLIENT_ID:
        return []
    endpoint = "/movies/trending" if content_type == "movie" else "/shows/trending"
    headers = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": TRAKT_CLIENT_ID
    }
    try:
        response = requests.get(
            f"{TRAKT_API_URL}{endpoint}",
            headers=headers,
            params={"limit": min(limit, 100)},
            timeout=10
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        print(f"Trakt trending 失敗: {exc}")
        return []
    key = "movie" if content_type == "movie" else "show"
    results = []
    for entry in payload:
        meta = entry.get(key) or {}
        ids = meta.get('ids', {})
        tmdb_id = ids.get('tmdb')
        if not tmdb_id:
            continue
        results.append({
            "tmdb_id": tmdb_id,
            "title": meta.get('title'),
            "year": meta.get('year'),
            "watchers": entry.get('watchers', 0),
            "slug": ids.get('slug')
        })
    return results


def fetch_justwatch_popular(content_type="movie", limit=20, country=None):
    locale = (country or JUSTWATCH_COUNTRY or "tw").lower()
    if not locale:
        return []
    url = f"{JUSTWATCH_API_BASE}/{locale}/popular"
    payload = {
        "page_size": min(limit, 50),
        "page": 1,
        "content_types": ["show" if content_type == "tv" else content_type]
    }
    try:
        response = requests.post(url, json=payload, timeout=10)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:
        print(f"JustWatch popular 失敗: {exc}")
        return []
    results = []
    for item in data.get('items', []):
        title = item.get('title') or item.get('original_title')
        year = item.get('original_release_year')
        popularity = item.get('popularity', 0)
        if not title:
            continue
        results.append({
            "title": title,
            "year": year,
            "popularity": popularity
        })
    return results


def _build_justwatch_map(content_type):
    entries = fetch_justwatch_popular(content_type=content_type, limit=30)
    mapping = {}
    for entry in entries:
        key = _title_year_key(entry.get('title'), entry.get('year'))
        if key and key not in mapping:
            mapping[key] = entry.get('popularity', 0)
    return mapping


def build_hot_list_from_sources(content_type="movie", limit=HOT_CACHE_LIMIT):
    if content_type == "game":
        cards = fetch_steam_games(limit=limit)
        for card in cards:
            card['source'] = 'steam'
        return cards

    trending = fetch_trakt_trending(content_type, limit=limit * 2)
    tmdb_ids = [entry.get('tmdb_id') for entry in trending if entry.get('tmdb_id')]
    tmdb_cards = fetch_tmdb_cards_for_ids(tmdb_ids, content_type)
    card_lookup = {card.get('id'): card for card in tmdb_cards}
    justwatch_map = _build_justwatch_map(content_type)

    combined = []
    used_ids = set()
    for entry in trending:
        tmdb_id = entry.get('tmdb_id')
        if not tmdb_id or tmdb_id in used_ids:
            continue
        card = card_lookup.get(tmdb_id)
        if not card:
            continue
        watchers = entry.get('watchers', 0)
        year = _extract_year_from_date((card.get('ratings') or {}).get('release_date'))
        jw_key = _title_year_key(card.get('title'), year)
        jw_pop = justwatch_map.get(jw_key, 0)
        base_heat = card.get('heat_score', 0) or 0
        card_heat = base_heat + watchers * 250 + jw_pop * 100
        card['heat_score'] = card_heat
        card['heat_factors'] = {
            "trakt_watchers": watchers,
            "justwatch_popularity": jw_pop
        }
        card['source'] = 'trending'
        combined.append(card)
        used_ids.add(tmdb_id)
        if len(combined) >= limit:
            break

    if len(combined) < limit:
        fallback = fetch_tmdb_items(content_type, limit=limit, genre=None, start_page=1, max_pages=2) or []
        for card in fallback:
            cid = card.get('id')
            if cid in used_ids:
                continue
            card['source'] = 'tmdb'
            combined.append(card)
            used_ids.add(cid)
            if len(combined) >= limit:
                break

    combined.sort(key=lambda x: x.get('heat_score', 0), reverse=True)
    return combined[:limit]


def _ensure_hot_cache_entry(content_type):
    entry = HOT_CACHE.setdefault(content_type, _empty_hot_entry())
    need_refresh = (
        not entry.get('items') or
        (time.time() - entry.get('updated', 0)) > HOT_CACHE_TTL
    )
    if need_refresh:
        entry['items'] = build_hot_list_from_sources(content_type, limit=HOT_CACHE_LIMIT)
        entry['updated'] = time.time()
        save_hot_cache(HOT_CACHE)
    return entry


def refresh_hot_cache(content_type):
    HOT_CACHE[content_type] = {
        "items": build_hot_list_from_sources(content_type, limit=HOT_CACHE_LIMIT),
        "updated": time.time()
    }
    save_hot_cache(HOT_CACHE)
    return HOT_CACHE[content_type]


def get_hot_candidates(content_type, limit, genre=None, page=1):
    entry = _ensure_hot_cache_entry(content_type)
    items = entry.get('items', [])
    filtered = filter_by_genre(items, genre, content_type) if genre else filter_by_genre(items, None, content_type)
    start = max(0, (page - 1) * limit)
    slice_items = filtered[start:start + limit]
    if not slice_items and filtered:
        slice_items = filtered[:limit]
    if not slice_items:
        entry = refresh_hot_cache(content_type)
        items = entry.get('items', [])
        filtered = filter_by_genre(items, genre, content_type) if genre else filter_by_genre(items, None, content_type)
        slice_items = filtered[start:start + limit]
    return slice_items

def fetch_steam_app_details(appid):
    """呼叫 Steam appdetails API 取得單款遊戲細節"""
    if not appid:
        return {}
    params = {
        "appids": appid,
        "l": STEAM_LANGUAGE,
        "cc": STEAM_COUNTRY
    }
    try:
        response = requests.get(STEAM_APP_DETAILS_URL, params=params, timeout=10)
        response.raise_for_status()
        payload = response.json().get(str(appid), {})
        if not payload.get("success"):
            return {}
        return payload.get("data", {})
    except Exception as e:
        print(f"Error fetching Steam app {appid}: {e}")
        return {}


def fetch_steam_reviews(appid, limit=2):
    """抓取 Steam 評論摘要與部分文字"""
    url = f"{STEAM_REVIEWS_URL}/{appid}"
    params = {
        "json": 1,
        "language": "all",
        "num_per_page": limit,
        "purchase_type": "all"
    }
    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        print(f"Error fetching Steam reviews {appid}: {exc}")
        return {}


def _steam_sentiment_from_reviews(summary):
    positives = summary.get('total_positive', 0)
    negatives = summary.get('total_negative', 0)
    total = positives + negatives
    if total == 0:
        return ai_analyze_sentiment("")
    pos_ratio = int((positives / total) * 100)
    neg_ratio = int((negatives / total) * 100)
    neu_ratio = max(0, 100 - pos_ratio - neg_ratio)
    return {
        "pos_ratio": pos_ratio,
        "neu_ratio": neu_ratio,
        "neg_ratio": neg_ratio,
        "pros": [summary.get('review_score_desc', 'Mostly Positive'), f"正評 {positives}"],
        "cons": [f"負評 {negatives}", "數據來源：Steam"]
    }


def build_steam_card(details, item, reviews_payload):
    description = details.get("about_the_game") or details.get("short_description") or item.get("headline") or "暫無介紹"
    short_desc = details.get('short_description', description)
    genres = [g.get('description') for g in details.get('genres', []) if g.get('description')]
    header_img = details.get("header_image") or item.get("large_capsule_image") or item.get("capsule_image") or item.get("small_capsule_image") or ""
    review_summary = reviews_payload.get('query_summary', {})
    review_snippets = []
    for review in reviews_payload.get('reviews', [])[:2]:
        snippet_text = (review.get('review') or '')[:420]
        review_snippets.append({
            "author": review.get('author', {}).get('steamid', 'Steam User'),
            "content": snippet_text,
            "voted_up": review.get('voted_up', True)
        })
    review_text = '\n'.join(s.get('content', '') for s in review_snippets if s.get('content'))
    steam_sentiment = _steam_sentiment_from_reviews(review_summary)
    sentiment = ai_analyze_sentiment(review_text) if review_text else steam_sentiment
    if not sentiment:
        sentiment = steam_sentiment

    recommendations = details.get('recommendations', {}).get('total', 0)
    metacritic = details.get('metacritic', {}).get('score')
    release_date = details.get('release_date', {}).get('date')
    price_info = details.get('price_overview', {})

    heat_score = recommendations or (review_summary.get('total_positive', 0) * 2)
    if metacritic:
        heat_score += metacritic * 50

    card = {
        "id": details.get('steam_appid') or item.get('id'),
        "type": "game",
        "title": details.get('name') or item.get('name', '未知遊戲'),
        "img": header_img,
        "match": f"{min(99, max(70, int((review_summary.get('review_score', 7) / 10) * 100)))}%",
        "desc": description,
        "summary": ai_generate_summary(short_desc, {"title": details.get('name') or item.get('name'), "genres": genres}),
        "genres": genres,
        "heat_score": heat_score,
        "reviews": sentiment,
        "community_reviews": review_snippets,
        "ratings": {
            "score": review_summary.get('review_score'),
            "description": review_summary.get('review_score_desc'),
            "positive": review_summary.get('total_positive'),
            "negative": review_summary.get('total_negative'),
            "total": review_summary.get('total_reviews'),
            "price": price_info.get('final_formatted'),
            "metacritic": metacritic,
            "release_date": release_date
        }
    }
    return card

def fetch_steam_detail_card(appid, item=None):
    """組合單款遊戲的完整卡片資料"""
    details = fetch_steam_app_details(appid)
    if not details:
        return None
    reviews_payload = fetch_steam_reviews(appid)
    return build_steam_card(details, item or {}, reviews_payload)

def fetch_steam_brief_items(limit=12, page=1):
    """取得 Steam 熱門清單的簡版資料"""
    params = {"l": STEAM_LANGUAGE, "cc": STEAM_COUNTRY}
    try:
        response = requests.get(STEAM_FEATURED_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"Error fetching Steam featured list: {e}")
        return [], False

    candidate_groups = ["top_sellers", "specials", "coming_soon", "new_releases"]
    candidate_items = []
    for group in candidate_groups:
        candidate_items.extend(data.get(group, {}).get("items", []))

    if not candidate_items:
        return [], False

    start_index = max(0, (page - 1) * limit)
    sliced = candidate_items[start_index:start_index + (limit * 2)]
    cards = []
    seen_ids = set()
    for item in sliced:
        appid = item.get("id")
        if not appid or appid in seen_ids:
            continue
        seen_ids.add(appid)
        card = {
            "id": appid,
            "type": "game",
            "title": item.get("name") or "未知遊戲",
            "img": item.get("large_capsule_image") or item.get("capsule_image") or "",
            "desc": item.get("headline") or "Steam 熱門遊戲",
            "summary": "",
            "match": "",
            "is_brief": True
        }
        cards.append(card)
        if len(cards) >= limit:
            break
    has_more = len(candidate_items) > start_index + len(cards)
    return cards, has_more

def fallback_steam_games():
    """API 失敗時的備援資料"""
    return [
        {
            "id": 1245620,
            "title": "Elden Ring",
            "img": "https://cdn.akamai.steamstatic.com/steam/apps/1245620/header.jpg",
            "match": "99%",
            "desc": "起身吧，褪色者。本遊戲為開放世界魂系遊戲的巔峰之作。",
            "summary": ai_generate_summary("在廣闊的交界地探索，挑戰半神，成為艾爾登之王。", {"title": "Elden Ring", "genres": ["RPG", "動作"]}),
            "reviews": ai_analyze_sentiment(""),
            "heat_score": 9500,
            "type": "game",
            "genres": ["RPG", "動作"],
            "community_reviews": [],
            "ratings": {"score": 9.5, "positive": 980000, "negative": 65000, "total": 1045000}
        },
        {
            "id": 1091500,
            "title": "Cyberpunk 2077",
            "img": "https://cdn.akamai.steamstatic.com/steam/apps/1091500/header.jpg",
            "match": "94%",
            "desc": "《電馭叛客 2077》是一款開放世界動作冒險遊戲。",
            "summary": ai_generate_summary("在夜城尋找永生晶片，體驗極致的賽博龐克生活。", {"title": "Cyberpunk 2077", "genres": ["RPG", "開放世界"]}),
            "reviews": ai_analyze_sentiment(""),
            "heat_score": 8800,
            "type": "game",
            "genres": ["RPG", "開放世界"],
            "community_reviews": [],
            "ratings": {"score": 8.8, "positive": 850000, "negative": 120000, "total": 970000}
        }
    ]

def fetch_steam_games(limit=6):
    """向 Steam 官方 API 取得熱門遊戲並轉換為前端需要的結構"""
    params = {"l": STEAM_LANGUAGE, "cc": STEAM_COUNTRY}
    try:
        response = requests.get(STEAM_FEATURED_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"Error fetching Steam featured list: {e}")
        return fallback_steam_games()

    candidate_groups = ["top_sellers", "specials", "coming_soon"]
    candidate_items = []
    for group in candidate_groups:
        candidate_items.extend(data.get(group, {}).get("items", []))

    selected = []
    seen_ids = set()
    for item in candidate_items:
        appid = item.get("id")
        if not appid or appid in seen_ids:
            continue
        seen_ids.add(appid)
        selected.append(item)
        if len(selected) >= limit:
            break

    if not selected:
        return fallback_steam_games()

    cards = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
        futures = {
            executor.submit(fetch_steam_detail_card, item.get("id"), item): item.get("id")
            for item in selected if item.get("id")
        }
        for future in as_completed(futures):
            card = future.result()
            if card:
                cards.append(card)
            if len(cards) >= limit:
                break

    if not cards:
        return fallback_steam_games()
    return cards


def search_steam_games(query, limit=10):
    if not query:
        return []
    url = "https://store.steampowered.com/api/storesearch/"
    params = {
        "term": query,
        "cc": STEAM_COUNTRY,
        "l": STEAM_LANGUAGE
    }
    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        print(f"Error searching Steam store: {exc}")
        return []
    items = payload.get('items', []) if isinstance(payload, dict) else []
    if not items:
        return []
    selected = []
    seen = set()
    for item in items:
        appid = item.get('id')
        if not appid or appid in seen:
            continue
        seen.add(appid)
        selected.append(item)
        if len(selected) >= limit:
            break
    cards = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS) as executor:
        futures = {executor.submit(fetch_steam_detail_card, entry.get('id'), entry): entry.get('id') for entry in selected if entry.get('id')}
        for future in as_completed(futures):
            card = future.result()
            if card:
                cards.append(card)
            if len(cards) >= limit:
                break
    return cards


def filter_by_genre(cards, genre, content_type=None):
    if not cards:
        return []
    filtered = []
    aliases = _genre_aliases(content_type, genre) if genre else []
    for card in cards:
        if is_adult_content(card):
            continue
        if not aliases:
            filtered.append(card)
            continue
        genres = _normalize_genre_list(card.get('genres'))
        if any(alias in genres for alias in aliases):
            filtered.append(card)
    return filtered


def fetch_cards_by_type(content_type, limit, genre=None, page=1, prefer_hot=True):
    cards = []
    if prefer_hot:
        hot_candidates = get_hot_candidates(content_type, limit=max(limit * 3, limit), genre=genre, page=page)
        cards = filter_by_genre(hot_candidates, genre, content_type)
    if not cards:
        fetch_limit = max(limit * 2, limit + 4)
        source_cards = []
        if content_type == 'game':
            source_cards = fetch_steam_games(limit=fetch_limit)
        elif content_type in ('movie', 'tv'):
            start_page = max(1, ((page - 1) * TMDB_FETCH_PAGES) + 1)
            source_cards = fetch_tmdb_items(
                content_type,
                limit=fetch_limit,
                genre=genre,
                start_page=start_page,
                max_pages=TMDB_FETCH_PAGES
            )
        cards = filter_by_genre(source_cards, genre, content_type)
        if not cards and genre and content_type in ('movie', 'tv'):
            fallback_cards = fetch_tmdb_items(
                content_type,
                limit=fetch_limit,
                genre=None,
                start_page=1,
                max_pages=TMDB_FETCH_PAGES
            )
            cards = filter_by_genre(fallback_cards, genre, content_type)
    if not cards:
        return []
    return cards[:limit]


def build_recommendation(content_type, user_id, limit, genre=None, page=1):
    candidate_limit = max(limit * 3, limit + 4)
    candidates = fetch_cards_by_type(content_type, candidate_limit, genre=genre, page=page, prefer_hot=True)
    candidates = filter_seen_cards(candidates, user_id, content_type)
    if not candidates:
        candidates = fetch_cards_by_type(content_type, candidate_limit, genre=genre, page=page, prefer_hot=False)
    if not candidates:
        return []
    return recommend_from_candidates(candidates, user_id, content_type, limit)

# ================= ROUTES =================

@app.route('/')
def index():
    return render_template('CineMatch.html')

def _require_tmdb_key(content_type):
    return content_type in ('movie', 'tv') and TMDB_API_KEY == "YOUR_TMDB_API_KEY"


@app.route('/api/gacha')
def gacha():
    content_type = request.args.get('type', 'movie')
    user_id = request.args.get('user_id')
    genre = request.args.get('genre')
    try:
        limit = int(request.args.get('limit', 6))
    except ValueError:
        limit = 6
    limit = max(1, min(limit, 10))
    try:
        page = int(request.args.get('page', 1))
    except ValueError:
        page = 1
    page = max(1, page)

    if _require_tmdb_key(content_type):
        return jsonify([{"title": "請設定 TMDb Key", "summary": "請在 config.json 填入 TMDB_API_KEY", "img": "", "reviews": ai_analyze_sentiment(""), "type": content_type}])

    pool = fetch_cards_by_type(content_type, limit * 4, genre=genre, page=page, prefer_hot=True)
    pool = filter_seen_cards(pool, user_id, content_type)
    random.shuffle(pool)
    cards = pool[:limit]
    if not cards:
        fallback = fetch_cards_by_type(content_type, limit * 2, genre=genre, page=page, prefer_hot=False)
        random.shuffle(fallback)
        cards = fallback[:limit]
    mark_items_seen(user_id, content_type, [card.get('id') for card in cards if card.get('id')])
    return jsonify(cards)


@app.route('/api/recommendations')
def recommendations():
    content_type = request.args.get('type', 'movie')
    user_id = request.args.get('user_id')
    genre = request.args.get('genre')
    try:
        limit = int(request.args.get('limit', 8))
    except ValueError:
        limit = 8
    limit = max(1, min(limit, 20))
    try:
        page = int(request.args.get('page', 1))
    except ValueError:
        page = 1
    page = max(1, page)
    view_mode = request.args.get('view', 'full')

    if _require_tmdb_key(content_type):
        return jsonify({"error": "缺少 TMDB_API_KEY"}), 400

    if view_mode == 'brief':
        if content_type in ('movie', 'tv'):
            cards, has_more = fetch_tmdb_brief_items(content_type, limit=limit, genre=genre, page=page)
        else:
            cards, has_more = fetch_steam_brief_items(limit=limit, page=page)
        return jsonify({"items": cards, "has_more": has_more})

    cards = build_recommendation(content_type, user_id, limit, genre=genre, page=page)
    if not cards:
        cards = fetch_cards_by_type(content_type, limit, genre=genre, page=page, prefer_hot=False)
    return jsonify(cards)

@app.route('/api/steam/featured')
def steam_featured():
    """額外提供 Steam 熱門清單，方便前端遊戲介面使用"""
    try:
        limit = int(request.args.get('limit', 6))
    except ValueError:
        limit = 6
    limit = max(1, min(limit, 20))
    cards = fetch_steam_games(limit=limit)
    return jsonify(cards)


@app.route('/api/auth/register', methods=['POST'])
def register_account():
    try:
        payload = request.get_json(silent=True) or {}
        username = sanitize_username(payload.get('username'))
        password = (payload.get('password') or '').strip()
        if not username or not password:
            return jsonify({"error": "帳號與密碼必填"}), 400
        if username in USER_ACCOUNTS:
            return jsonify({"error": "帳號已存在"}), 400
        if len(password) < 4:
            return jsonify({"error": "密碼至少需 4 個字元"}), 400
        USER_ACCOUNTS[username] = {
            "password": generate_password_hash(password, method='pbkdf2:sha256', salt_length=16)
        }
        save_user_accounts(USER_ACCOUNTS)
        return jsonify({"status": "ok", "user_id": username})
    except Exception as exc:
        print(f"註冊處理失敗: {exc}")
        return jsonify({"error": "註冊發生錯誤，請稍後再試"}), 500


@app.route('/api/auth/login', methods=['POST'])
def login_account():
    payload = request.get_json(silent=True) or {}
    username = sanitize_username(payload.get('username'))
    password = (payload.get('password') or '').strip()
    if not username or not password:
        return jsonify({"error": "帳號與密碼必填"}), 400
    record = USER_ACCOUNTS.get(username)
    if not record or not check_password_hash(record.get('password', ''), password):
        return jsonify({"error": "帳號或密碼錯誤"}), 401
    token = secrets.token_hex(32)
    AUTH_TOKENS[token] = username
    return jsonify({"token": token, "user_id": username})


@app.route('/api/auth/logout', methods=['POST'])
def logout_account():
    token = request.headers.get('X-Auth-Token')
    if token in AUTH_TOKENS:
        AUTH_TOKENS.pop(token, None)
    return jsonify({"status": "ok"})


@app.route('/api/preferences', methods=['GET', 'POST', 'DELETE'])
def update_preferences():
    if request.method == 'GET':
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({"error": "user_id 必填"}), 400
        if not validate_token(user_id):
            return jsonify({"error": "未授權"}), 401
        profile = get_user_profile(user_id)
        return jsonify(profile.get('liked_items', {}))
    payload = request.get_json(silent=True) or {}
    user_id = payload.get('user_id')
    item_id = payload.get('item_id')
    item_type = payload.get('item_type', 'movie')
    genres = payload.get('genres')
    if not user_id or item_id is None:
        return jsonify({"error": "user_id 與 item_id 必填"}), 400
    if not validate_token(user_id):
        return jsonify({"error": "未授權"}), 401
    try:
        item_id = int(item_id)
    except (ValueError, TypeError):
        pass
    if request.method == 'DELETE':
        remove_user_preference(user_id, item_id, item_type, genres)
        return jsonify({"status": "removed"})
    record_user_preference(user_id, item_id, item_type, genres)
    return jsonify({"status": "ok"})


@app.route('/api/profile')
def profile_summary():
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({"error": "user_id 必填"}), 400
    if not validate_token(user_id):
        return jsonify({"error": "未授權"}), 401
    summary = get_user_profile_summary(user_id)
    return jsonify(summary)


@app.route('/api/item_detail')
def item_detail():
    content_type = request.args.get('type', 'movie')
    item_id = request.args.get('id')
    if not item_id:
        return jsonify({"error": "id 必填"}), 400
    if content_type in ('movie', 'tv'):
        if _require_tmdb_key(content_type):
            return jsonify({"error": "缺少 TMDB_API_KEY"}), 400
        card = fetch_tmdb_detail_card(item_id, content_type)
    elif content_type == 'game':
        card = fetch_steam_detail_card(int(item_id))
    else:
        return jsonify({"error": "不支援的類型"}), 400
    if not card:
        return jsonify({"error": "找不到內容"}), 404
    return jsonify(card)


@app.route('/api/search')
def search_items():
    content_type = request.args.get('type', 'movie')
    query = (request.args.get('q') or '').strip()
    try:
        limit = int(request.args.get('limit', 10))
    except ValueError:
        limit = 10
    limit = max(1, min(limit, 20))
    if not query:
        return jsonify({"error": "缺少搜尋關鍵字"}), 400
    if content_type in ('movie', 'tv'):
        if _require_tmdb_key(content_type):
            return jsonify({"error": "缺少 TMDB_API_KEY"}), 400
        cards = search_tmdb_items(query, content_type, limit=limit)
    elif content_type == 'game':
        cards = search_steam_games(query, limit=limit)
    else:
        return jsonify({"error": "不支援的類型"}), 400
    return jsonify(cards)

if __name__ == '__main__':
    print("啟動 CineMatch AI 引擎...")
    app.run(debug=True, port=5000)
