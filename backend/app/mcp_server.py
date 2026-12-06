import logging
import hashlib
import uuid
from typing import Optional
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .database import SessionLocal
from .models import TestRun, TestCase, TestRunStatus, ApiKey, TestSuite
from fastapi import HTTPException
from .auth import verify_token, lookup_api_key
from .access import get_accessible_environment, get_accessible_suite

logger = logging.getLogger(__name__)

# Initialize the FastMCP Server
leaka_mcp = FastMCP("leaka-mcp-server")

def _verify_api_key(db, token: str) -> str:
    """Verifies either a Supabase JWT or a Leaka API Key and returns the owner_id."""
    try:
        claims = verify_token(token)
        return claims["sub"]
    except Exception:
        pass
        
    # Rejects unknown, EXPIRED and runner-scope keys (the MCP/IDE surface needs a
    # developer key; "CI Runner (Exec Only)" keys are not valid here).
    api_key = lookup_api_key(db, token, required_scope="developer")
    if not api_key:
        raise ValueError("Invalid or expired API Key or JWT Token")
    return api_key.owner_id

# --- Define Leaka Orchestration Tools ---

@leaka_mcp.tool()
async def trigger_test_suite(suite_id: int, api_key: str = Field(..., description="Leaka API Key for auth"), environment_id: int = None) -> str:
    """
    Trigger a Leaka AI test suite to run dynamically against the specified environment.
    Use this to start End-to-End testing.
    """
    db = SessionLocal()
    try:
        owner_id = _verify_api_key(db, api_key)
        
        suite = db.query(TestSuite).filter(TestSuite.id == suite_id, TestSuite.owner_id == owner_id).first()
        if not suite:
            return f"Error: Suite {suite_id} not found."
            
        cases = db.query(TestCase).filter(TestCase.suite_id == suite_id).all()
        if not cases:
            return "Suite has no test cases to run."

        if environment_id is not None:
            try:
                get_accessible_environment(db, environment_id, {"sub": owner_id})
            except HTTPException:
                return f"Error: Environment {environment_id} not found."

        from .dispatch import _dispatch_run_task

        run_group_id = str(uuid.uuid4())
        job_ids = []
        for tc in cases:
            job_id = uuid.uuid4().hex
            run_name = f"[Suite] {suite.name} — {tc.name}"
            run = TestRun(
                job_id=job_id,
                run_group_id=run_group_id,
                owner_id=owner_id,
                test_case_id=tc.id,
                workspace_id=tc.workspace_id,
                name=run_name,
                prompt=tc.prompt,
                target_url=tc.target_url,
                success_criteria=tc.success_criteria,
                assertions=tc.assertions,
                status=TestRunStatus.PENDING,
            )
            db.add(run)
            db.flush()

            task_id = _dispatch_run_task(
                job_id=job_id,
                name=run.name,
                prompt=tc.prompt,
                target_url=tc.target_url or "",
                success_criteria=tc.success_criteria,
                use_vision=True,
                max_steps=50,
                test_case_id=tc.id,
                owner_id=owner_id,
                environment_id=environment_id
            )
            run.task_id = task_id
            job_ids.append(job_id)

        db.commit()
        return f"Successfully authorized user {owner_id}. Test suite {suite_id} triggered with {len(job_ids)} test runs. Job IDs: {', '.join(job_ids)}"
    except Exception as e:
        db.rollback()
        return f"Auth or Execution Error: {str(e)}"
    finally:
        db.close()

@leaka_mcp.tool()
async def get_test_status(run_id: str, api_key: str = Field(..., description="Leaka API Key for auth")) -> str:
    """
    Check the current status and results of a triggered Leaka AI test run.
    """
    db = SessionLocal()
    try:
        owner_id = _verify_api_key(db, api_key)
        run = db.query(TestRun).filter(TestRun.job_id == run_id, TestRun.owner_id == owner_id).first()
        if not run:
            return f"Error: Test run {run_id} not found or access denied."
        
        status_msg = f"Status: {run.status.value}. "
        if run.is_successful is not None:
            status_msg += f"Passed: {run.is_successful}. "
        if run.rca_category:
            status_msg += f"Failure Category: {run.rca_category}."
            
        return status_msg
    except Exception as e:
        return f"Error: {str(e)}"
    finally:
        db.close()

@leaka_mcp.tool()
async def analyze_failure(run_id: str, api_key: str = Field(..., description="Leaka API Key for auth")) -> str:
    """
    Retrieve the DOM snapshot, logs, and error trace from a failed Leaka test run.
    Pass this into your context window to quickly debug and fix the application code.
    """
    db = SessionLocal()
    try:
        owner_id = _verify_api_key(db, api_key)
        run = db.query(TestRun).filter(TestRun.job_id == run_id, TestRun.owner_id == owner_id).first()
        if not run:
            return f"Error: Test run {run_id} not found."
        
        if run.is_successful:
            return "Test passed successfully. No failure to analyze."
            
        return f"Failure Analysis for {run_id}:\nSteps Executed: {run.live_steps}\nCategory: {run.rca_category}\nError: {run.error_message}"
    except Exception as e:
        return f"Error: {str(e)}"
    finally:
        db.close()

@leaka_mcp.tool()
async def quarantine_test(test_id: int, api_key: str = Field(..., description="Leaka API Key for auth")) -> str:
    """
    Quarantine a flaky or failing test so it doesn't block the CI/CD pipeline.
    """
    db = SessionLocal()
    try:
        owner_id = _verify_api_key(db, api_key)
        tc = db.query(TestCase).filter(TestCase.id == test_id, TestCase.owner_id == owner_id).first()
        if not tc:
            return f"Error: Test Case {test_id} not found or access denied."
            
        tc.is_quarantined = True
        db.commit()
        return f"Test {test_id} successfully quarantined. It will no longer block CI/CD pipelines."
    except Exception as e:
        return f"Error: {str(e)}"
    finally:
        db.close()

@leaka_mcp.tool()
async def create_test_case(name: str, target_url: str, prompt: str, success_criteria: str, api_key: str = Field(..., description="Leaka API Key for auth"), suite_id: int = None) -> str:
    """
    Create a new Leaka AI test case using natural language instructions.
    """
    db = SessionLocal()
    try:
        owner_id = _verify_api_key(db, api_key)
        if suite_id is not None:
            try:
                get_accessible_suite(db, suite_id, {"sub": owner_id})
            except HTTPException:
                return f"Error: Suite {suite_id} not found."
        tc = TestCase(
            name=name,
            target_url=target_url,
            prompt=prompt,
            success_criteria=success_criteria,
            owner_id=owner_id,
            suite_id=suite_id
        )
        db.add(tc)
        db.commit()
        db.refresh(tc)
        return f"Successfully created test case '{name}' with ID {tc.id}."
    except Exception as e:
        return f"Error: {str(e)}"
    finally:
        db.close()
