"""Prompt templates for generating AI counterparts of human texts, per domain."""

import random

TEMPLATES: dict[str, list[str]] = {
    "news": [
        'Write a news article with the headline "{title}".',
        'You are a journalist. Write the article for this headline: "{title}".',
    ],
    "reddit": [
        'Write a Reddit post titled "{title}".',
        'Write the body of a Reddit post with the title "{title}", as the person posting it.',
    ],
    "reviews": [
        'Write a movie review of "{title}".',
        'Write a user review of the film "{title}" like the ones on IMDb.',
    ],
    "wiki": [
        'Write a Wikipedia-style article about "{title}".',
        'Write an encyclopedic introduction to the topic "{title}".',
    ],
    "abstracts": [
        'Write the abstract of a scientific paper titled "{title}".',
    ],
    "books": [
        'Write a plot summary of the book "{title}".',
    ],
    "recipes": [
        'Write a recipe for "{title}" with ingredients and directions.',
    ],
    "poetry": [
        'Write a poem titled "{title}".',
    ],
    "email": [
        'Write an email with the subject line "{title}".',
        'Write a work email to a colleague. Subject: "{title}".',
    ],
    "qa": [
        'Answer this question as a reply on a Q&A forum: "{title}"',
        'Explain like I\'m five: {title}',
    ],
    "opinion": [
        'Write a persuasive opinion post arguing: "{title}".',
        'Write a blog post about your view that {title}',
    ],
    "comment": [
        'Write a short online comment replying to a post titled "{title}".',
    ],
    "essay": [
        'Write a student essay responding to this prompt: "{title}".',
    ],
    "product_review": [
        'Write an Amazon product review titled "{title}".',
        'Write a customer review of a product you bought. Review title: "{title}".',
    ],
    "yelp": [
        'Write a Yelp review of {title}.',
    ],
}

# Many real users ask models to sound human, so a share of jobs carries such instructions.
STYLES: list[tuple[str, float]] = [
    ("", 0.55),
    (" Write in a casual, natural tone.", 0.12),
    (" Make it sound like a real person wrote it, not an AI. Avoid lists and headings.", 0.13),
    (" Keep it plain: no markdown, no bullet points.", 0.1),
    (" Write it in the first person.", 0.1),
]


def pick_style(rng: random.Random) -> str:
    roll = rng.random()
    for style, weight in STYLES:
        roll -= weight
        if roll <= 0:
            return style
    return ""


EDIT_TEMPLATES: list[str] = [
    "Improve the following text: fix grammar and make it read better, but keep the meaning, voice and length.",
    "Polish this text so it sounds more professional. Keep roughly the same length.",
    "Lightly edit this text for clarity and flow. Do not add new content.",
]


def build_prompt(job: dict, rng: random.Random) -> tuple[str, str]:
    if job.get("kind") == "edit":
        instruction = rng.choice(EDIT_TEMPLATES)
        return f"{instruction} Output only the revised text.\n\n{job['human_text']}", "edit"

    templates = TEMPLATES.get(job["domain"]) or ['Write a text titled "{title}".']
    base = rng.choice(templates).format(title=job["title"].strip())
    style = pick_style(rng)
    length = f" About {job['target_words']} words."
    tail = " Output only the text itself, without a title or any comments."
    return base + length + style + tail, style.strip()
