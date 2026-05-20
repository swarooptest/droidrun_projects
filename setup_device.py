#!/usr/bin/env python3
"""
Smart DroidRun Pre-flight Setup Checker
=======================================
- Checks device connection and ping first
- Detects if DroidRun APK is already installed
- Only installs APK if missing (avoids unnecessary reinstalls)
- Acts as setup verification before running main scripts
"""
import subprocess
import asyncio
import os
import sys
from pathlib import Path
from datetime import datetime

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

# Try importing AdbTools with error handling
try:
    from droidrun import AdbTools

    HAS_ADBTOOLS = True
except ImportError as e:
    print(f"⚠️ AdbTools import failed: {e}")
    HAS_ADBTOOLS = False

# Setup tracking file
SETUP_COMPLETE_FILE = Path("./data/droidrun_setup_complete.txt")


def check_device_connection():
    """Check if device is connected via ADB"""
    try:
        result = subprocess.run(["adb", "devices"], capture_output=True, text=True)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            # Look for connected devices (skip header line)
            devices = [line for line in lines[1:] if line.strip() and 'device' in line]
            if devices:
                device_id = devices[0].split()[0]
                return True, device_id
            return False, None
        return False, None
    except FileNotFoundError:
        print("❌ ADB not found in PATH")
        return False, None
    except Exception as e:
        print(f"❌ ADB error: {e}")
        return False, None


def test_droidrun_ping():
    """Test DroidRun connection with ping"""
    try:
        result = subprocess.run(["droidrun", "ping"], capture_output=True, text=True, timeout=10)

        if result.returncode == 0:
            response = result.stdout.strip()
            return True, response
        else:
            error = result.stderr.strip() if result.stderr else "Unknown error"
            return False, error

    except subprocess.TimeoutExpired:
        return False, "Ping timed out (10s)"
    except FileNotFoundError:
        return False, "DroidRun command not found"
    except Exception as e:
        return False, str(e)


def check_droidrun_apk_installed():
    """Check if DroidRun Portal APK is already installed on device"""
    try:
        # Check if DroidRun Portal package is installed
        result = subprocess.run([
            "adb", "shell", "pm", "list", "packages", "com.droidrun.portal"
        ], capture_output=True, text=True)

        if result.returncode == 0:
            is_installed = "com.droidrun.portal" in result.stdout
            return is_installed, result.stdout.strip()
        return False, "Failed to check packages"

    except Exception as e:
        return False, f"Error checking APK: {e}"


def check_droidrun_accessibility_service():
    """Check if DroidRun accessibility service is enabled"""
    try:
        # Check enabled accessibility services
        result = subprocess.run([
            "adb", "shell", "settings", "get", "secure", "enabled_accessibility_services"
        ], capture_output=True, text=True)

        if result.returncode == 0:
            services = result.stdout.strip()
            is_enabled = "com.droidrun.portal" in services
            return is_enabled, services
        return False, "Failed to check accessibility services"

    except Exception as e:
        return False, f"Error checking accessibility: {e}"


def install_droidrun_apk():
    """Install DroidRun APK only if needed"""
    print("🔧 Installing DroidRun Portal APK...")

    try:
        result = subprocess.run(["droidrun", "setup"], check=True, capture_output=True, text=True)

        if result.stdout:
            print(f"📋 Setup output:\n{result.stdout.strip()}")

        # Mark setup as complete
        mark_setup_complete()
        return True, "Installation completed successfully"

    except subprocess.CalledProcessError as e:
        error_msg = e.stderr.strip() if e.stderr else str(e)
        return False, f"Installation failed: {error_msg}"
    except Exception as e:
        return False, f"Installation error: {e}"


def mark_setup_complete():
    """Mark DroidRun setup as completed"""
    SETUP_COMPLETE_FILE.parent.mkdir(exist_ok=True)
    with open(SETUP_COMPLETE_FILE, 'w') as f:
        f.write(f"DroidRun setup completed at: {datetime.now().isoformat()}\n")


async def test_device_communication():
    """Test device communication using available methods"""
    print("\n🔍 Testing device communication...")

    if not HAS_ADBTOOLS:
        print("⚠️ AdbTools not available - skipping advanced device tests")
        return True, "AdbTools unavailable but basic tests passed"

    try:
        # Try to create AdbTools instance (check if create method exists)
        if hasattr(AdbTools, 'create'):
            tools = await AdbTools.create()
        else:
            # Try alternative initialization method
            tools = AdbTools()

        print("✅ Device communication test successful!")
        return True, "Device communication working"

    except Exception as e:
        print(f"⚠️ Advanced device communication test failed: {e}")
        print("💡 Basic ADB connection is working, this may be a framework issue")
        return False, str(e)


async def comprehensive_device_check():
    """Comprehensive pre-flight device check"""
    print("🚀 DROIDRUN PRE-FLIGHT DEVICE CHECK")
    print("=" * 50)

    all_good = True
    issues = []

    # Step 1: Check ADB device connection
    print("\n📱 Step 1: Checking device connection...")
    connected, device_id = check_device_connection()

    if connected:
        print(f"✅ Device connected: {device_id}")
    else:
        print("❌ No device connected via ADB")
        print("🔧 Please connect your Android device and enable USB debugging")
        return False

    # Step 2: Test DroidRun ping (indicates APK is working)
    print("\n🏓 Step 2: Testing DroidRun ping...")
    ping_ok, ping_response = test_droidrun_ping()

    if ping_ok:
        print(f"✅ DroidRun ping successful: {ping_response}")
        apk_working = True
    else:
        print(f"❌ DroidRun ping failed: {ping_response}")
        apk_working = False

    # Step 3: Check APK installation status
    print("\n📦 Step 3: Checking DroidRun APK installation...")
    apk_installed, apk_info = check_droidrun_apk_installed()

    if apk_installed:
        print("✅ DroidRun Portal APK is installed")
    else:
        print("❌ DroidRun Portal APK not found")
        all_good = False

    # Step 4: Check accessibility service
    print("\n♿ Step 4: Checking accessibility service...")
    accessibility_ok, accessibility_info = check_droidrun_accessibility_service()

    if accessibility_ok:
        print("✅ DroidRun accessibility service enabled")
    else:
        print("❌ DroidRun accessibility service not enabled")
        if not apk_working:
            all_good = False

    # Step 5: Install/fix if needed
    if not apk_working or not apk_installed:
        print("\n🔧 Step 5: Installing/fixing DroidRun setup...")

        install_ok, install_msg = install_droidrun_apk()
        if install_ok:
            print(f"✅ {install_msg}")

            # Re-test ping after installation
            print("\n🔄 Re-testing DroidRun ping...")
            ping_ok, ping_response = test_droidrun_ping()
            if ping_ok:
                print(f"✅ Post-install ping successful: {ping_response}")
                all_good = True
            else:
                print(f"❌ Post-install ping still failing: {ping_response}")
                all_good = False
                issues.append("APK installed but ping still fails")
        else:
            print(f"❌ {install_msg}")
            all_good = False
            issues.append("APK installation failed")
    else:
        print("\n✅ Step 5: DroidRun setup already complete - no installation needed")

    # Step 6: Test device communication (optional)
    print("\n🔍 Step 6: Testing device communication framework...")
    comm_ok, comm_msg = await test_device_communication()
    if not comm_ok:
        issues.append("Device communication framework issues")

    # Final summary
    print("\n" + "=" * 50)
    if all_good and ping_ok:
        print("🎉 ALL PRE-FLIGHT CHECKS PASSED!")
        print("✅ Device connected and responsive")
        print("✅ DroidRun Portal APK installed and working")
        print("✅ Ready to run main testing scripts")
        print("\n▶️ You can now run your main demo/testing scripts")
        return True
    else:
        print("❌ PRE-FLIGHT CHECK ISSUES FOUND:")
        for issue in issues:
            print(f"   • {issue}")

        if ping_ok:
            print("\n💡 DroidRun ping works, so basic functionality is available")
            print("   Some advanced features may not work, but you can try running scripts")
        else:
            print("\n🔧 Please fix the issues above before running main scripts")

        return False


async def main():
    """Main entry point"""

    # Check for command line arguments
    if len(sys.argv) > 1:
        if sys.argv[1] == "--help":
            print("🔧 DroidRun Pre-flight Setup Checker Options:")
            print("   python setup_droidrun.py        # Full pre-flight check")
            print("   python setup_droidrun.py --help # Show this help")
            return

    # Run comprehensive device check
    success = await comprehensive_device_check()

    if success:
        print(f"\n🚀 System ready for mobile testing!")
    else:
        print(f"\n⚠️ Please resolve issues before proceeding")

    return success


if __name__ == "__main__":
    asyncio.run(main())