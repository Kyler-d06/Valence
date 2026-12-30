"""Stable educational concepts, not live inventory or arbitrary factual guesses."""
import re
TERMS={
    "ram":"RAM is working memory used by programs and the operating system. Local AI can also keep weights, context or offloaded data there.",
    "vram":"VRAM is the graphics processor's working memory. Models that fit in fast VRAM can often generate faster than models that need frequent CPU-memory transfers.",
    "cpu":"A CPU is a general-purpose processor, useful for deterministic tools, orchestration and some model inference.",
    "gpu":"A GPU processes many numerical operations in parallel, which can accelerate model inference.",
    "local ai":"Local AI runs computation on your own device rather than requiring a remote service. Supported tools, model quality and hardware limits still matter.",
    "local ai model":"A local AI model is a trained model running on your own device. It may still need an inference engine, memory and task-specific verification.",
    "local models":"Local models can generate text, summarize, classify or help with code depending on their training and runtime. Their capability on a task needs measurement; they do not automatically gain permission or verified knowledge.",
    "language model":"A language model predicts and generates text using learned statistical patterns. It is not inherently a verifier or permission system.",
    "large language model":"A large language model predicts and generates text from learned patterns; larger size does not guarantee correctness on a specific task.",
    "rag":"Retrieval-augmented generation retrieves relevant source material before generating an answer. Citations and independent checks are still necessary.",
    "quantization":"Quantization represents model weights or other values with reduced precision to lower memory and compute demand. It can affect accuracy, so compare on held-out tasks.",
    "context window":"A context window is the bounded amount of input and generated text a model can process together. It is not durable memory across conversations.",
}
def concept(raw):
    if type(raw) is not str or len(raw)>180:return None
    text=raw.casefold().strip().rstrip("?.!").strip()
    text=re.sub(r"^(?:(?:can|could|would) you |please )","",text,count=1)
    definition=re.fullmatch(r"(?:what (?:is|are)|explain|define|tell me about) (?:a |an |the )?(.+?)(?: in simple terms| briefly)?",text)
    if not definition:
        definition=re.fullmatch(r"what does (.+) mean",text)
    if not definition:
        definition=re.fullmatch(r"(?:how does (.+?) work|why does (.+?) matter|what can (.+?) do)",text)
        if definition:
            subject=next((x for x in definition.groups() if x),None)
            if subject=="local ai models":subject="local models"
            if subject in TERMS:return [subject]
    if definition and definition[1] in TERMS:return [definition[1]]
    compare=re.fullmatch(r"(?:(?:what is the )?difference between |compare )?(.+?) (?:versus|vs\.?|and) (.+)",text)
    if compare and compare[1] in TERMS and compare[2] in TERMS and compare[1]!=compare[2]:
        return [compare[1],compare[2]]
    return None

def describe(terms):
    return " ".join(TERMS[t] for t in terms)+" This is a general explanation, not a measurement of the current laptop."

def general_question(raw):
    return bool(re.match(r"(?i)^(?:(?:please |(?:could|can|would) you )?)(?:what|why|how|who|where|when|which|explain|tell me about|describe|define)\b",raw.strip()))
