"""Consistent photography briefs, keyed by paths below static/images/."""

ART_DIRECTION = (
    "Warm, upscale Indian barbershop, natural light, photorealistic photography, "
    "rich wood and brass details. No text, no logos, no recognisable real people "
    "or brands. Any people are fictional, with faces turned away from camera. "
)

PROMPTS: dict[str, str] = {
    "hero.jpg": ART_DIRECTION + "Wide interior with leather barber chairs and sunlit mirrors.",
    "default.jpg": ART_DIRECTION + "Still life of unbranded scissors, comb and folded towels.",
    "services/haircut.jpg": ART_DIRECTION + "Barber carefully cutting an adult client's hair.",
    "services/beard-trim.jpg": ART_DIRECTION + "Close-up of a precise beard trim with a comb.",
    "services/facial.jpg": ART_DIRECTION + "Relaxing facial treatment with a clay mask and towels.",
    "services/hair-wash.jpg": ART_DIRECTION + "Gentle hair wash at a clean ceramic shampoo basin.",
    "services/shaving.jpg": ART_DIRECTION + "Traditional shave with lather and a straight razor.",
    "services/hair-colour.jpg": ART_DIRECTION + "Professional hair colouring with brush and bowl.",
    "services/kids-haircut.jpg": ART_DIRECTION + "Gentle child's haircut, parent beside the chair.",
    "services/groom-package.jpg": ART_DIRECTION + "Wedding groom's hair and beard styling session.",
}
