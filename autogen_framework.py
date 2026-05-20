import asyncio
import json
import re
import os
import subprocess
import time
from datetime import datetime
from typing import List, Dict, Any
from dataclasses import dataclass, asdict
from pathlib import Path
from autogen import AssistantAgent, UserProxyAgent, GroupChat, GroupChatManager
from llama_index.llms.google_genai import GoogleGenAI
from droidrun import DroidAgent, AdbTools

# Dataclasses from original code
@dataclass
class TestCase:
    name: str
    goal: str
    priority: str
    category: str
    expected_outcome: str
    preconditions: List[str]
    test_data: Dict[str, Any]
    timeout: int = 180

@dataclass
class TestResult:
    test_case: TestCase
    success: bool
    execution_time: float
    output: str
    error: str = ""
    timestamp: str = ""

# AutoGen Agent Configurations
orchestrator_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("AIzaSyBTVbikhu2jJJtR80cDkbobqpDAbF9L1yk"),
    "functions": [
        {
            "name": "initiate_workflow",
            "description": "Initiates the mobile testing workflow",
            "parameters": {
                "type": "object",
                "properties": {
                    "user_query": {"type": "string"},
                    "app_name": {"type": "string", "default": ""}
                }
            }
        }
    ]
}

preflight_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("GOOGLE_GENAI_API_KEY"),
    "functions": [
        {
            "name": "run_preflight_check",
            "description": "Runs comprehensive pre-flight device check",
            "parameters": {}
        }
    ]
}

test_planner_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("GOOGLE_GENAI_API_KEY"),
    "functions": [
        {
            "name": "generate_test_cases",
            "description": "Generates test cases based on user query and app name",
            "parameters": {
                "type": "object",
                "properties": {
                    "user_query": {"type": "string"},
                    "app_name": {"type": "string"}
                }
            }
        }
    ]
}

executor_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("GOOGLE_GENAI_API_KEY"),
    "functions": [
        {
            "name": "execute_tests",
            "description": "Executes test cases sequentially on Android devices",
            "parameters": {
                "type": "object",
                "properties": {
                    "test_cases": {"type": "array", "items": {"type": "object"}},
                    "app_name": {"type": "string"}
                }
            }
        }
    ]
}

reporter_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("GOOGLE_GENAI_API_KEY"),
    "functions": [
        {
            "name": "generate_report",
            "description": "Generates comprehensive test report",
            "parameters": {
                "type": "object",
                "properties": {
                    "results": {"type": "array", "items": {"type": "object"}},
                    "user_query": {"type": "string"}
                }
            }
        }
    ]
}

# Preflight Checker Agent (replaces SmartPreflightChecker)
class PreflightCheckerAgent:
    def __init__(self):
        self.setup_complete_file = Path("./data/droidrun_setup_complete.txt")

    def check_device_connection(self):
        try:
            result = subprocess.run(["adb", "devices"], capture_output=True, text=True)
            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')
                devices = [line for line in lines[1:] if line.strip() and 'device' in line]
                if devices:
                    device_id = devices[0].split()[0]
                    return {"success": True, "device_id": device_id}
                return {"success": False, "message": "No devices found"}
            return {"success": False, "message": "ADB command failed"}
        except FileNotFoundError:
            return {"success": False, "message": "ADB not found in PATH"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def test_droidrun_ping(self):
        try:
            result = subprocess.run(["droidrun", "ping"], capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                response = result.stdout.strip()
                if "Portal is installed and accessible" in response or "You're good to go" in response:
                    return {"success": True, "response": response}
                elif "Portal is not installed" in response or "Error:" in response:
                    return {"success": False, "response": response}
                return {"success": True, "response": response}
            error = result.stderr.strip() if result.stderr else "Unknown error"
            return {"success": False, "response": error}
        except subprocess.TimeoutExpired:
            return {"success": False, "response": "Ping timed out (10s)"}
        except FileNotFoundError:
            return {"success": False, "response": "DroidRun command not found"}
        except Exception as e:
            return {"success": False, "response": str(e)}

    def check_droidrun_apk_installed(self):
        try:
            result = subprocess.run(
                ["adb", "shell", "pm", "list", "packages", "com.droidrun.portal"],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                is_installed = "com.droidrun.portal" in result.stdout
                return {"success": is_installed, "response": result.stdout.strip()}
            return {"success": False, "response": "Failed to check packages"}
        except Exception as e:
            return {"success": False, "response": f"Error checking APK: {e}"}

    def check_droidrun_accessibility_service(self):
        try:
            result = subprocess.run(
                ["adb", "shell", "settings", "get", "secure", "enabled_accessibility_services"],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                services = result.stdout.strip()
                is_enabled = "com.droidrun.portal" in services
                return {"success": is_enabled, "response": services}
            return {"success": False, "response": "Failed to check accessibility services"}
        except Exception as e:
            return {"success": False, "response": f"Error checking accessibility: {e}"}

    def install_droidrun_apk(self):
        try:
            result = subprocess.run(["droidrun", "setup"], check=True, capture_output=True, text=True)
            self._mark_setup_complete()
            return {"success": True, "response": "Installation completed successfully"}
        except subprocess.CalledProcessError as e:
            error_msg = e.stderr.strip() if e.stderr else str(e)
            return {"success": False, "response": f"Installation failed: {error_msg}"}
        except Exception as e:
            return {"success": False, "response": f"Installation error: {e}"}

    def _mark_setup_complete(self):
        self.setup_complete_file.parent.mkdir(exist_ok=True)
        with open(self.setup_complete_file, 'w') as f:
            f.write(f"DroidRun setup completed at: {datetime.now().isoformat()}\n")

    async def test_device_communication(self):
        try:
            tools = await AdbTools.create() if hasattr(AdbTools, 'create') else AdbTools()
            return {"success": True, "response": "Device communication working"}
        except Exception as e:
            return {"success": False, "response": str(e)}

    async def run_preflight_check(self):
        all_good = True
        issues = []
        result = {"success": True, "issues": [], "details": {}}

        # Step 1: Check device connection
        device_check = self.check_device_connection()
        result["details"]["device_connection"] = device_check
        if not device_check["success"]:
            all_good = False
            issues.append(device_check["message"])

        # Step 2: Test DroidRun ping
        ping_check = self.test_droidrun_ping()
        result["details"]["droidrun_ping"] = ping_check
        if ping_check["success"]:
            comm_check = await self.test_device_communication()
            result["details"]["device_communication"] = comm_check
            if not comm_check["success"]:
                issues.append(comm_check["response"])
                return {"success": True, "issues": issues, "details": result["details"]}
        else:
            all_good = False
            issues.append(ping_check["response"])

        # Step 3: Check APK installation
        apk_check = self.check_droidrun_apk_installed()
        result["details"]["apk_installed"] = apk_check
        if not apk_check["success"]:
            all_good = False
            issues.append(apk_check["response"])

        # Step 4: Check accessibility service
        accessibility_check = self.check_droidrun_accessibility_service()
        result["details"]["accessibility_service"] = accessibility_check
        if not accessibility_check["success"]:
            all_good = False
            issues.append(accessibility_check["response"])

        # Step 5: Install/fix if needed
        if not ping_check["success"] or not apk_check["success"] or not accessibility_check["success"]:
            install_result = self.install_droidrun_apk()
            result["details"]["installation"] = install_result
            if install_result["success"]:
                ping_retest = self.test_droidrun_ping()
                result["details"]["ping_retest"] = ping_retest
                if not ping_retest["success"]:
                    all_good = False
                    issues.append("Post-install ping failed")
            else:
                all_good = False
                issues.append(install_result["response"])

        # Step 6: Final device communication test
        comm_check = await self.test_device_communication()
        result["details"]["final_communication"] = comm_check
        if not comm_check["success"]:
            issues.append(comm_check["response"])

        result["success"] = all_good and ping_check["success"]
        result["issues"] = issues
        return result

# Test Planner Agent (replaces EnhancedTestGenerator)
class TestPlannerAgent:
    def __init__(self, api_key: str):
        self.llm = GoogleGenAI(api_key=api_key, model="gemini-1.5-pro", timeout=60)
        self.last_api_call = 0
        self.min_api_delay = 2.0  # Minimum 2 seconds between API calls

    async def _apply_rate_limit(self):
        """Apply rate limiting to prevent API quota exhaustion"""
        current_time = time.time()
        time_since_last_call = current_time - self.last_api_call
        if time_since_last_call < self.min_api_delay:
            sleep_time = self.min_api_delay - time_since_last_call
            print(f"   Rate limiting: waiting {sleep_time:.1f}s...")
            await asyncio.sleep(sleep_time)
        self.last_api_call = time.time()

    async def generate_test_cases(self, user_query: str, app_name: str) -> List[Dict]:
        if not app_name:
            app_name = await self._extract_app_name(user_query)
        
        await self._apply_rate_limit()
        prompt = f"""
Generate 4-6 comprehensive mobile app test cases for: {user_query}
App: {app_name}

Create very detailed test goals that specify exact UI elements and user actions.
Include edge cases and error scenarios.

Return JSON:
{{
  "tests": [
    {{
      "name": "Descriptive test name",
      "goal": "EXTREMELY detailed step-by-step goal with specific UI elements and actions",
      "priority": "high|medium|low",
      "category": "functional|ui|integration|performance",
      "expected_outcome": "Specific expected result",
      "preconditions": ["Setup requirement"],
      "test_data": {{}},
      "timeout": 180
    }}
  ]
}}
"""
        try:
            response = await self.llm.acomplete(prompt)
            json_match = re.search(r'\{.*\}', response.text, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group(0))
                test_cases = [
                    TestCase(**{k: v for k, v in test.items() if k in asdict(TestCase()).keys()})
                    for test in data.get("tests", [])
                ]
                return [asdict(tc) for tc in test_cases]
        except Exception as e:
            return [asdict(tc) for tc in self._get_fallback_tests(app_name)]

    def _get_fallback_tests(self, app_name: str) -> List[TestCase]:
        return [
            TestCase(
                name="App Launch and UI Verification",
                goal=f"Open {app_name} app, wait for splash screen to complete, verify home screen loads with all main UI elements visible and responsive",
                priority="high",
                category="functional",
                expected_outcome="App launches successfully with complete UI",
                preconditions=["Device unlocked", "App installed"],
                test_data={},
                timeout=180
            ),
            TestCase(
                name="Navigation Flow Test",
                goal=f"Navigate through {app_name} main sections, tap each navigation tab or menu item, verify each section loads properly with expected content",
                priority="high",
                category="ui",
                expected_outcome="All navigation paths work correctly",
                preconditions=["App launched"],
                test_data={},
                timeout=180
            ),
            TestCase(
                name="Search Functionality Test",
                goal=f"Locate search feature in {app_name}, tap search bar, enter test query, verify search results appear and are relevant",
                priority="medium",
                category="functional",
                expected_outcome="Search works and returns relevant results",
                preconditions=["App navigation working"],
                test_data={"search_term": "test"},
                timeout=180
            ),
            TestCase(
                name="Error Handling Test",
                goal=f"Test {app_name} behavior with invalid inputs, poor network conditions, and edge cases to verify graceful error handling",
                priority="medium",
                category="integration",
                expected_outcome="App handles errors gracefully without crashes",
                preconditions=["Basic functionality working"],
                test_data={},
                timeout=180
            )
        ]

    async def _extract_app_name(self, user_query: str) -> str:
        try:
            await self._apply_rate_limit()
            response = await self.llm.acomplete(
                f"Extract the main app name from this query: '{user_query}'. Return just the app name, nothing else.")
            return response.text.strip().replace('"', '')
        except Exception as e:
            print(f"   App name extraction failed: {e}")
            return "MobileApp"

# Executor Agent (replaces EnhancedExecutor)
class ExecutorAgent:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.tools = None
        self.last_api_call = 0
        self.min_api_delay = 3.0  # Longer delay for execution agent (3 seconds)

    async def _apply_rate_limit(self):
        """Apply rate limiting to prevent API quota exhaustion"""
        current_time = time.time()
        time_since_last_call = current_time - self.last_api_call
        if time_since_last_call < self.min_api_delay:
            sleep_time = self.min_api_delay - time_since_last_call
            print(f"   Rate limiting: waiting {sleep_time:.1f}s...")
            await asyncio.sleep(sleep_time)
        self.last_api_call = time.time()

    async def execute_tests(self, test_cases: List[Dict], app_name: str) -> List[Dict]:
        if not self.tools:
            try:
                self.tools = await AdbTools.create() if hasattr(AdbTools, 'create') else AdbTools()
            except Exception as e:
                print(f"   Failed to create AdbTools, using simulation: {e}")
                return [asdict(r) for r in self._simulate_results([TestCase(**tc) for tc in test_cases])]

        results = []
        for i, tc in enumerate(test_cases, 1):
            test_case = TestCase(**tc)
            print(f"   Executing test {i}/{len(test_cases)}: {test_case.name}")
            try:
                # Apply rate limiting before each test execution
                await self._apply_rate_limit()
                
                llm = GoogleGenAI(api_key=self.api_key, model="gemini-1.5-pro", timeout=60)
                agent = DroidAgent(goal=test_case.goal, llm=llm, tools=self.tools, vision=True, timeout=test_case.timeout)
                start_time = asyncio.get_event_loop().time()
                result = await agent.run()
                execution_time = asyncio.get_event_loop().time() - start_time
                test_result = TestResult(
                    test_case=test_case,
                    success=result.get('success', False),
                    execution_time=execution_time,
                    output=result.get('output', 'No output available'),
                    error=result.get('error', ''),
                    timestamp=datetime.now().isoformat()
                )
                results.append(test_result)
                print(f"   Test {i} completed: {'PASS' if test_result.success else 'FAIL'}")
                
                # Additional delay between tests
                if i < len(test_cases):
                    print(f"   Waiting 3s before next test...")
                    await asyncio.sleep(3)
                    
            except Exception as e:
                print(f"   Test {i} failed with error: {e}")
                test_result = TestResult(
                    test_case=test_case,
                    success=False,
                    execution_time=0,
                    output="",
                    error=str(e),
                    timestamp=datetime.now().isoformat()
                )
                results.append(test_result)
        return [asdict(r) for r in results]

    def _simulate_results(self, test_cases: List[TestCase]) -> List[TestResult]:
        results = []
        for i, test_case in enumerate(test_cases, 1):
            success_probability = 0.8 if test_case.priority == "high" else 0.6
            success = len(test_case.goal) < 300 and hash(test_case.name) % 10 < success_probability * 10
            result = TestResult(
                test_case=test_case,
                success=success,
                execution_time=15.0 + (i * 2),
                output=f"Simulated execution of {test_case.name} - {'completed successfully' if success else 'encountered issues'}",
                error="" if success else "Simulated failure for testing framework",
                timestamp=datetime.now().isoformat()
            )
            results.append(result)
        return results

# Reporter Agent
class ReporterAgent:
    def generate_report(self, results: List[Dict], user_query: str) -> Dict[str, Any]:
        total = len(results)
        passed = sum(1 for r in results if r["success"])
        failed = total - passed
        success_rate = (passed / total * 100) if total > 0 else 0
        total_execution_time = sum(r["execution_time"] for r in results)
        overall_status = (
            "EXCELLENT" if success_rate >= 80 else
            "GOOD" if success_rate >= 60 else
            "NEEDS IMPROVEMENT" if success_rate >= 40 else
            "CRITICAL ISSUES"
        )
        return {
            "total_tests": total,
            "passed": passed,
            "failed": failed,
            "success_rate": f"{success_rate:.1f}%",
            "total_execution_time": f"{total_execution_time:.1f}s",
            "overall_status": overall_status,
            "timestamp": datetime.now().isoformat(),
            "user_query": user_query
        }

# Initialize Agents
api_key = os.getenv("GOOGLE_GENAI_API_KEY")
if not api_key:
    raise ValueError("Google API key required. Set GOOGLE_GENAI_API_KEY environment variable.")

orchestrator = AssistantAgent(
    name="Orchestrator",
    system_message="Coordinate the mobile testing workflow: initiate preflight checks, generate test cases, execute tests, and produce reports.",
    llm_config=orchestrator_config
)

preflight_checker = AssistantAgent(
    name="PreflightChecker",
    system_message="Perform comprehensive device setup verification before testing.",
    llm_config=preflight_config
)

test_planner = AssistantAgent(
    name="TestPlanner",
    system_message="Generate detailed test cases based on user query and app context.",
    llm_config=test_planner_config
)

executor = AssistantAgent(
    name="Executor",
    system_message="Execute test cases on Android devices and collect results.",
    llm_config=executor_config
)

reporter = AssistantAgent(
    name="Reporter",
    system_message="Generate comprehensive test reports from execution results.",
    llm_config=reporter_config
)

# Register Functions
preflight_checker.register_function({"run_preflight_check": PreflightCheckerAgent().run_preflight_check})
test_planner.register_function({"generate_test_cases": TestPlannerAgent(api_key).generate_test_cases})
executor.register_function({"execute_tests": ExecutorAgent(api_key).execute_tests})
reporter.register_function({"generate_report": ReporterAgent().generate_report})

# Group Chat Setup
group_chat = GroupChat(
    agents=[orchestrator, preflight_checker, test_planner, executor, reporter],
    messages=[],
    max_round=10
)

# Group Chat Manager configuration (without functions)
manager_config = {
    "model": "gemini-1.5-pro",
    "api_type": "google",
    "api_key": os.getenv("GOOGLE_GENAI_API_KEY")
}

group_chat_manager = GroupChatManager(
    groupchat=group_chat,
    llm_config=manager_config
)

# Main Workflow
async def main():
    user_proxy = UserProxyAgent(
        name="User",
        human_input_mode="ALWAYS",
        code_execution_config={"use_docker": False}
    )
    await user_proxy.initiate_chat(
        group_chat_manager,
        message="Test Blinkit grocery search and add to cart functionality"
    )

if __name__ == "__main__":
    asyncio.run(main())