"""Fixed quality prompt set. Scored prompts have unambiguous expected answers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from bench.workloads import WEATHER_TOOL, make_document

Kind = Literal["exact", "tool", "code", "needle", "open"]


@dataclass(frozen=True)
class QualityPrompt:
    id: str
    kind: Kind
    messages: list[dict]
    expect: str | None = None
    tools: list | None = None
    tests: str | None = None


def _user(text: str) -> list[dict]:
    return [{"role": "user", "content": text}]


def _tool(name: str, desc: str, props: dict[str, str], required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object",
                       "properties": {k: {"type": t} for k, t in props.items()},
                       "required": list(props) if required is None else required}}}


_ONLY = " Answer with only the final answer, no explanation."

_EXACT = [
    ("mul", "What is 17 * 23?", "391"),
    ("pow", "What is 2 to the power of 10?", "1024"),
    ("sub", "What is 1000 - 387?", "613"),
    ("capital", "What is the capital city of Australia?", "canberra"),
    ("gold", "What is the chemical symbol for gold?", "au"),
    ("reverse", "Reverse the string 'stressed'.", "desserts"),
    ("leap", "How many days are in a leap year?", "366"),
    ("sum100", "What is the sum of the integers from 1 to 100?", "5050"),
    ("arith", "What is 144 / 12 * 7?", "84"),
    ("primes", "What is the sum of the first six prime numbers?", "41"),
    ("planet", "Which is the largest planet in our solar system?", "jupiter"),
    ("binary", "Convert the binary number 1101 to decimal.", "13"),
    ("alpha", "How many letters does the alphabetically first of these words have: pear, banana, mango?", "6"),
    ("percent", "What is 15% of 240?", "36"),
    ("strlen", "How many characters are in the string 'hello world' (including the space)?", "11"),
]

_WEATHER = WEATHER_TOOL
_ADD = _tool("add", "Add two numbers.", {"a": "number", "b": "number"})
_SEARCH = _tool("search_web", "Search the web.", {"query": "string"})
_EMAIL = _tool("send_email", "Send an email.",
               {"to": "string", "subject": "string", "body": "string"})
_TIMER = _tool("set_timer", "Set a countdown timer.", {"minutes": "number"})
_STOCK = _tool("get_stock_price", "Get a stock price by ticker symbol.", {"ticker": "string"})
_FX = _tool("convert_currency", "Convert an amount between currencies.",
            {"amount": "number", "from_currency": "string", "to_currency": "string"})
_TRANSLATE = _tool("translate", "Translate text.", {"text": "string", "target_language": "string"})

_TOOLS = [
    ("weather", "What's the weather like in Tokyo right now?", "get_weather", [_WEATHER, _ADD]),
    ("add", "Use the calculator tool to add 48 and 19.", "add", [_ADD, _WEATHER]),
    ("search", "Search the web for the latest llama.cpp release notes.", "search_web",
     [_SEARCH, _WEATHER]),
    ("email", "Email bob@example.com with the subject 'Lunch' and the body 'Noon works for me.'",
     "send_email", [_EMAIL, _SEARCH]),
    ("timer", "Set a timer for 15 minutes.", "set_timer", [_TIMER, _EMAIL]),
    ("stock", "What is the current price of the stock with ticker NVDA?", "get_stock_price",
     [_STOCK, _FX]),
    ("fx", "Convert 250 USD to EUR.", "convert_currency", [_FX, _STOCK, _ADD]),
    ("translate", "Translate 'good morning' into Spanish.", "translate",
     [_TRANSLATE, _SEARCH, _WEATHER]),
]

_FMT = " Reply with a single ```python code block containing only the function definition."

_CODE = [
    ("is_palindrome",
     "Write a Python function is_palindrome(s) that returns True if the string s reads the "
     "same forwards and backwards, ignoring case and non-alphanumeric characters.",
     "assert is_palindrome('A man, a plan, a canal: Panama')\n"
     "assert not is_palindrome('hello')\nassert is_palindrome('')"),
    ("fizzbuzz",
     "Write a Python function fizzbuzz(n) returning a list of strings for 1..n: 'Fizz' for "
     "multiples of 3, 'Buzz' for multiples of 5, 'FizzBuzz' for both, else the number as a string.",
     "assert fizzbuzz(5) == ['1', '2', 'Fizz', '4', 'Buzz']\n"
     "assert fizzbuzz(15)[-1] == 'FizzBuzz'\nassert fizzbuzz(0) == []"),
    ("flatten",
     "Write a Python function flatten(x) that flattens arbitrarily nested lists of integers "
     "into a single flat list, preserving order.",
     "assert flatten([1, [2, [3, [4]], 5]]) == [1, 2, 3, 4, 5]\nassert flatten([]) == []\n"
     "assert flatten([[[]]]) == []"),
    ("word_count",
     "Write a Python function word_count(s) returning a dict mapping each lowercase word in s "
     "(split on whitespace) to the number of times it occurs.",
     "assert word_count('a b a') == {'a': 2, 'b': 1}\nassert word_count('A a') == {'a': 2}\n"
     "assert word_count('') == {}"),
    ("is_prime",
     "Write a Python function is_prime(n) that returns True if the integer n is prime.",
     "assert [i for i in range(20) if is_prime(i)] == [2, 3, 5, 7, 11, 13, 17, 19]\n"
     "assert not is_prime(-7)\nassert is_prime(7919)"),
    ("merge_sorted",
     "Write a Python function merge_sorted(a, b) that merges two sorted lists into one sorted list.",
     "assert merge_sorted([1, 3, 5], [2, 4]) == [1, 2, 3, 4, 5]\n"
     "assert merge_sorted([], [1]) == [1]\nassert merge_sorted([1, 1], [1]) == [1, 1, 1]"),
    ("gcd",
     "Write a Python function gcd(a, b) returning the greatest common divisor of two "
     "non-negative integers, without using the math module.",
     "assert gcd(12, 18) == 6\nassert gcd(17, 5) == 1\nassert gcd(0, 9) == 9"),
    ("roman",
     "Write a Python function to_roman(n) converting an integer from 1 to 3999 to a Roman "
     "numeral string.",
     "assert to_roman(4) == 'IV'\nassert to_roman(1994) == 'MCMXCIV'\n"
     "assert to_roman(3999) == 'MMMCMXCIX'"),
    ("chunk",
     "Write a Python function chunk(lst, n) that splits a list into consecutive sublists of "
     "length n; the last sublist may be shorter.",
     "assert chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]\nassert chunk([], 3) == []\n"
     "assert chunk([1, 2], 5) == [[1, 2]]"),
    ("valid_parens",
     "Write a Python function valid_parens(s) returning True if the brackets ()[]{} in s are "
     "balanced and properly nested.",
     "assert valid_parens('([]{})')\nassert not valid_parens('(]')\n"
     "assert not valid_parens('((')\nassert valid_parens('')"),
]

_DOC = make_document(32000)


def _plant(doc: str, fraction: float, sentence: str) -> str:
    sents = doc.split(". ")
    sents.insert(int(len(sents) * fraction), sentence.rstrip("."))
    return ". ".join(sents)


_NEEDLES = [
    ("needle_code", 0.25, "The vault passphrase is cobalt-heron-4471.",
     "What is the vault passphrase mentioned in the document?", "cobalt-heron-4471"),
    ("needle_time", 0.75, "The maintenance window begins at 14:52 on Tuesday.",
     "At what time does the maintenance window begin?", "14:52"),
]

_OPEN = [
    ("open_explain_kv", "Explain what a KV cache is in LLM inference and why it matters, in about 150 words."),
    ("open_quant", "Compare 3-bit and 4-bit weight quantization of a large language model: what is gained and what is lost?"),
    ("open_story", "Write a short story (about 200 words) about a lighthouse keeper who finds a message in a bottle."),
    ("open_email", "Draft a polite email to a colleague declining a meeting invitation and proposing an alternative time."),
    ("open_debug", "A Python script raises 'RecursionError: maximum recursion depth exceeded' in a recursive factorial function. Explain the likely causes and fixes."),
    ("open_summary", "Summarize the plot of Romeo and Juliet in exactly three sentences."),
    ("open_tradeoff", "Should a small team use microservices or a monolith for a new product? Give a balanced recommendation."),
    ("open_sql", "Write a SQL query that returns the top 3 customers by total order value from tables customers(id, name) and orders(id, customer_id, amount), and explain it briefly."),
    ("open_reason", "A bat and a ball cost $1.10 together; the bat costs $1.00 more than the ball. How much is the ball? Show your reasoning step by step."),
    ("open_poem", "Write a four-line poem about the sea at night."),
]


def _build() -> list[QualityPrompt]:
    ps: list[QualityPrompt] = []
    for i, q, a in _EXACT:
        ps.append(QualityPrompt(f"exact_{i}", "exact", _user(q + _ONLY), a))
    for i, q, name, tools in _TOOLS:
        ps.append(QualityPrompt(f"tool_{i}", "tool", _user(q), name, tools))
    for i, q, tests in _CODE:
        ps.append(QualityPrompt(f"code_{i}", "code", _user(q + _FMT), None, None, tests))
    for i, frac, fact, q, a in _NEEDLES:
        text = f"{_plant(_DOC, frac, fact)}\n\n{q} Answer with only the answer."
        ps.append(QualityPrompt(i, "needle", _user(text), a))
    for i, q in _OPEN:
        ps.append(QualityPrompt(i, "open", _user(q)))
    return ps


PROMPTS: list[QualityPrompt] = _build()
