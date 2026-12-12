"""
Root Cause Analysis (RCA) Intelligence Engine.

This module evaluates forensic evidence captured during a test failure 
(error message, console logs, network errors, DOM state) and confidently 
categorizes the root cause to save engineers debugging time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Any
from pydantic import BaseModel

logger = logging.getLogger("revguard.intelligence.rca")

class RCAResult(BaseModel):
    category: str
    explanation: str


def _run_async(coro: Any) -> Any:
    """Safely execute an async coroutine from synchronous or active event-loop context."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: asyncio.run(coro))
            return future.result(timeout=60)
    else:
        return asyncio.run(coro)


def _extract_json_dict(text: str) -> dict[str, Any]:
    """Robustly extract a JSON dictionary from markdown blocks, braces, or messy completion text."""
    if not isinstance(text, str):
        return {}
    # 1. Try markdown code block ```json ... ```
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # 2. Try outer braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = text[start:end+1]
        try:
            return json.loads(candidate)
        except Exception:
            pass
    return {}


def analyze_failure(
    llm: Any,
    error_message: str,
    console_logs: str,
    har_data: str,
    dom_snapshot: Optional[str] = None,
    last_action: Optional[str] = None
) -> RCAResult:
    """
    Given forensic evidence, run it through the LLM with structured output or fallback parsing
    to categorize the root cause.
    """
    if not llm:
        return RCAResult(category="UNKNOWN", explanation="No LLM available for analysis.")

    # Filter out excessive HAR data to just the errors (status >= 400 or failed requests)
    # A full HAR file can be massive, so we do a quick reduction here.
    network_errors = []
    try:
        if har_data:
            har_json = json.loads(har_data)
            entries = har_json.get("log", {}).get("entries", [])
            for e in entries:
                status = e.get("response", {}).get("status", 0)
                if status >= 400 or status == 0:
                    req_url = e.get("request", {}).get("url", "")
                    method = e.get("request", {}).get("method", "")
                    error_text = e.get("response", {}).get("content", {}).get("text", "")
                    if status == 0:
                        error_text = e.get("response", {}).get("_error", "Unknown network failure")
                    network_errors.append(f"{method} {req_url} -> {status}: {error_text[:200]}")
    except Exception as exc:
        logger.warning(f"Failed to parse HAR data for RCA: {exc}")

    network_summary = "\n".join(network_errors) if network_errors else "No prominent network errors."
    
    # Truncate console logs and dom slightly to fit well
    console_summary = (console_logs[-2000:] if console_logs else "No console logs captured.")
    
    prompt = f"""
You are an expert QA Root Cause Analysis (RCA) engine for Leaka AI.
A browser automated test has failed. I will provide you with the forensic evidence.
Your job is to categorize the failure into EXACTLY ONE of the following categories, and provide a 1-2 sentence explanation.

Categories:
1. PRODUCT_BUG: The application behaved wrongly: it showed a wrong value, order or state compared with what the test expects (even with no errors at all), threw a visible error, returned a 500/400 from an API, or hit a Javascript exception that blocked execution.
2. ENVIRONMENT_TIMEOUT: The environment was too slow, a page took too long to load, or a 503/504 gateway timeout occurred.
3. FLAKY_SELECTOR: The test failed because an expected DOM element was not found (and self-healing failed), but there are no underlying network/JS errors indicating a product crash.
4. UNKNOWN: If none of the above cleanly apply.

--- EVIDENCE ---
Error Message from Agent: {error_message}
Last Action Attempted: {last_action or "None recorded"}

Network Errors (HAR subset):
{network_summary}

Console Logs (last 2000 chars):
{console_summary}
----------------

Evaluate the evidence carefully. If there is a 500 network error, it's a PRODUCT_BUG. If the agent reached the page and saw a wrong result (for example a total of $110 where $90 was expected), it's a PRODUCT_BUG. If a button is just missing with no errors, it's a FLAKY_SELECTOR.

Return the result as a JSON object with EXACTLY the keys "category" and "explanation".
Example format:
{{"category": "PRODUCT_BUG", "explanation": "API /login returned 500 internal server error."}}
"""

    # 1. LangChain model with .with_structured_output()
    if hasattr(llm, "with_structured_output"):
        try:
            structured_llm = llm.with_structured_output(RCAResult)
            if hasattr(structured_llm, "invoke"):
                return structured_llm.invoke(prompt)
            elif hasattr(structured_llm, "ainvoke"):
                return _run_async(structured_llm.ainvoke(prompt))
        except Exception as exc:
            logger.warning(f"LangChain structured output invocation failed: {exc}")

    # 2. browser_use model (SafeChatOpenRouter, ChatOpenRouter, etc.) with .ainvoke()
    if hasattr(llm, "ainvoke"):
        async def _call_bu_model() -> RCAResult:
            try:
                from browser_use.llm.messages import UserMessage
                messages = [UserMessage(content=prompt)]
            except Exception:
                messages = [{"role": "user", "content": prompt}]

            # Try structured output first
            try:
                res = await llm.ainvoke(messages, output_format=RCAResult)
                if isinstance(res, RCAResult):
                    return res
                if hasattr(res, "completion"):
                    if isinstance(res.completion, RCAResult):
                        return res.completion
                    if isinstance(res.completion, dict):
                        return RCAResult(**res.completion)
                    if isinstance(res.completion, str):
                        data = _extract_json_dict(res.completion)
                        if data and "category" in data:
                            return RCAResult(
                                category=str(data.get("category", "UNKNOWN")),
                                explanation=str(data.get("explanation", res.completion[:200]))
                            )
            except Exception as exc:
                logger.warning(f"browser_use structured ainvoke failed: {exc}")

            # Fallback to plain prompt completion without output_format
            try:
                res = await llm.ainvoke(messages)
                content = ""
                if hasattr(res, "completion") and isinstance(res.completion, str):
                    content = res.completion
                elif hasattr(res, "content") and isinstance(res.content, str):
                    content = res.content
                else:
                    content = str(res)

                data = _extract_json_dict(content)
                if data and "category" in data:
                    return RCAResult(
                        category=str(data.get("category", "UNKNOWN")),
                        explanation=str(data.get("explanation", content[:200]))
                    )
                return RCAResult(category="UNKNOWN", explanation=content[:200])
            except Exception as exc:
                logger.error(f"browser_use raw ainvoke failed: {exc}")
                raise

        try:
            return _run_async(_call_bu_model())
        except Exception as exc:
            logger.error(f"RCA browser_use async invocation failed: {exc}")

    # 3. Synchronous LLM fallback with .invoke()
    if hasattr(llm, "invoke"):
        try:
            res = llm.invoke(prompt)
            content = getattr(res, "content", str(res))
            data = _extract_json_dict(content)
            if data and "category" in data:
                return RCAResult(
                    category=str(data.get("category", "UNKNOWN")),
                    explanation=str(data.get("explanation", content[:200]))
                )
            return RCAResult(category="UNKNOWN", explanation=content[:200])
        except Exception as exc:
            logger.error(f"RCA sync invoke failed: {exc}")

    return RCAResult(category="UNKNOWN", explanation="RCA analysis unable to process with available LLM methods.")
