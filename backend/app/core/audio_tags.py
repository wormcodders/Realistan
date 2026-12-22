import re
from typing import List, Dict, Tuple

# Fish Audio Drama 3 Tag Catalog
SPEAKER_TAGS = [f"S{i}:" for i in range(16)]

# Official Fish Audio Emotions & Paralanguage Delivery Tags (https://docs.fish.audio/developer-guide/core-features/emotions)
POINT_EMOTION_TAGS = [
    # Core Emotions
    "[happy]", "[sad]", "[angry]", "[excited]", "[excitement]", "[calm]", "[nervous]",
    "[confident]", "[surprised]", "[scared]", "[worried]", "[tense]",
    "[urgent]", "[disappointed]", "[relieved]", "[somber]", "[hesitant]",
    "[frustrated]", "[curious]", "[amused]", "[sarcastic]", "[playful]", "[cheerful]",
    # Vocal Delivery & Paralanguage Expressions
    "[whisper]", "[sighs]", "[gasps]", "[laughs]", "[chuckles]", "[giggle]",
    "[clears throat]", "[gulps]", "[groans]", "[cries]", "[sobbing]", "[pants]",
    "[pause]", "[shouting]", "[trembling]"
]

SCOPED_TAGS = [
    ("<whisper>", "</whisper>"),
    ("<slow>", "</slow>"),
    ("<emphasis>", "</emphasis>"),
]

STYLE_PREFIXES = [
    "[with bright eager excitement]",
    "[in a tense nervous whisper]",
    "[coldly authoritative and menacing]",
    "[trembling in sheer terror]",
    "[with deep sorrow and heartbreak]",
    "[shouting furiously]",
    "[calm, gentle and reassuring]",
    "[exhausted and out of breath]",
    "[sarcastic and dismissive]",
]

# Physical environment sound cues that should be routed to SFX rather than voice drama
ENVIRONMENT_SOUND_KEYWORDS = [
    "door", "knock", "slam", "footstep", "footsteps", "walk", "gunshot", "shoot",
    "explosion", "thunder", "rain", "wind", "glass", "shatter", "siren", "bell",
    "creak", "engine", "car", "tires", "phone", "ring", "splash", "fire", "crack",
    "alarm", "buzz", "click", "static", "beep", "blast", "crash"
]

# Valid emotion & vocal delivery keywords supported by Fish Audio TTS
VALID_EMOTION_KEYWORDS = {
    "happy", "happily", "sad", "sadly", "angry", "angrily", "excited", "excitedly",
    "excitement", "excitment", "calm", "calmly", "nervous", "nervously", "confident",
    "surprised", "scared", "worried", "tense", "urgent", "urgently", "disappointed",
    "relieved", "somber", "hesitant", "hesitantly", "frustrated", "curious", "amused",
    "sarcastic", "sarcastically", "playful", "cheerful", "delighted", "thrilled",
    "ecstatic", "joy", "joyful", "warmly", "affectionate", "loving", "tender",
    "teasing", "sly", "mischievous", "whisper", "whispering", "whispers", "shout",
    "shouting", "shouts", "sigh", "sighs", "sighing", "gasp", "gasps", "gasping",
    "pause", "pauses", "chuckle", "chuckles", "chuckling", "laugh", "laughs",
    "laughing", "giggle", "giggles", "giggling", "clears throat", "throat", "gulp",
    "gulps", "cry", "cries", "crying", "sob", "sobs", "sobbing", "weep", "weeping",
    "tearful", "trembling", "pant", "pants", "panting", "breathes", "breath",
    "breathless", "exhale", "inhale", "slow", "fast", "emphasis", "gentle", "warm",
    "cold", "fearful", "shivering", "furious", "eager", "eagerly", "terrified",
    "shocked", "heartbroken", "menacing", "exhausted", "groan", "groans", "whimper",
    "whimpers", "snicker", "snickers", "snickering", "scoff", "scoffs", "snort",
    "yawn", "yawns", "hum", "hums", "humming", "soft", "softly", "loud", "loudly",
    "quiet", "quietly", "dramatic", "solemn", "serious", "mysterious", "sincere",
    "reassuring", "reassuringly", "encouraging", "mocking", "dryly", "deadpan", "stunned",
    "horrified", "panicked", "reluctantly", "thought", "thinking", "internal",
    "inner voice", "welcoming", "affectionately", "tenderly", "playfully",
    "cheerfully", "nostalgic", "melancholic", "annoyed", "irritated", "wistful",
    "wistfully", "proud", "proudly", "shy", "sheepish", "sheepishly", "hopeful",
    "hopefully", "gently", "brightly", "teasingly", "sympathetic", "concerned",
    "stern", "sternly", "firm", "firmly", "curiously", "cautious", "cautiously",
    "lighthearted", "dramatically", "emotionally", "sincerely", "warmth", "fond",
    "fondly", "grateful", "gratefully", "anxious", "anxiously", "bittersweet",
    "wry", "wryly", "thoughtful", "thoughtfully", "reflective", "confused",
    "bewildered", "awe", "awestruck", "reverent", "determined", "defiant",
    "pleading", "soothing", "cheer", "smiling", "narration", "narrator",
    "storytelling", "voiceover", "relief", "hesitation", "embarrassed",
    "flustered", "shy", "puzzled", "amusement", "smirking", "tease",
    "playfulness", "tender"
}

# Physical character action root stems that TTS cannot perform/speak
PHYSICAL_ACTION_ROOTS = (
    "walk", "step", "turn", "look", "glance", "stare", "point", "reach",
    "draw", "pull", "push", "grab", "hold", "pick", "drop", "sit",
    "stand", "nod", "shake", "wave", "smile", "frown", "grin", "blink",
    "shrug", "lean", "run", "crouch", "hide", "enter", "exit", "kneel",
    "touch", "move"
)

def extract_sfx_and_clean_dialogue(text: str) -> Tuple[str, List[str]]:
    """
    Cleans dialogue text for Fish Audio TTS:
    1. Keeps valid vocal emotion & paralanguage tags (e.g. [whisper], [tense], [sighs]).
    2. Strips physical character actions (e.g. [looks at John], [draws weapon]) because TTS cannot perform actions.
    3. Extracts physical environmental sounds (e.g. [door slams]) into SFX cues.
    Returns: (cleaned_dialogue, list_of_sfx_prompts)
    """
    from app.core.dialogue_processor import repair_missing_tag_brackets

    text = repair_missing_tag_brackets(text)
    found_sfx = []

    def replacer(match):
        content = match.group(1).lower().strip()

        # 1. Check if it matches an environment sound keyword
        is_env = any(kw in content for kw in ENVIRONMENT_SOUND_KEYWORDS)
        if is_env:
            found_sfx.append(content)
            return ""  # Remove physical sound from spoken line

        words = re.findall(r'\b\w+\b', content)

        # 2. Check if any word starts with a physical action root
        has_action = any(any(w.startswith(root) for root in PHYSICAL_ACTION_ROOTS) for w in words)
        if has_action:
            # Physical action cannot be spoken/performed by TTS; strip it out
            return ""

        # 3. Check if it contains at least one valid emotion/vocal keyword
        has_valid_emotion = any(w in VALID_EMOTION_KEYWORDS for w in words)
        if not has_valid_emotion:
            # Not a recognized emotion or vocal style tag; strip it
            return ""

        # Otherwise it's a valid vocal emotion or delivery cue (keep for Fish Audio)
        return match.group(0)

    # Process line by line to preserve speaker lines
    cleaned_lines = []
    for line in text.splitlines():
        cleaned_line = re.sub(r'\[([^\]]+)\]', replacer, line)
        cleaned_line = re.sub(r'[ \t]+', ' ', cleaned_line).strip()
        if cleaned_line:
            cleaned_lines.append(cleaned_line)

    cleaned = "\n".join(cleaned_lines) if cleaned_lines else text.strip()
    return cleaned, found_sfx

def get_drama3_tag_manifest() -> Dict:
    """Returns the full tag manifest for UI helper popups and prompt engineering."""
    return {
        "speaker_tags": SPEAKER_TAGS[:4],  # Default 4 character speakers S0-S3
        "point_emotion_tags": POINT_EMOTION_TAGS,
        "scoped_tags": [f"{s}text{e}" for s, e in SCOPED_TAGS],
        "style_prefixes": STYLE_PREFIXES,
    }
