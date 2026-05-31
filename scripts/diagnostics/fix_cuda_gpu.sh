#!/bin/bash

# CUDA/GPU Fix Script for ORACLE
# This script helps diagnose and fix CUDA/GPU configuration issues

set -e

echo "=========================================="
echo "ORACLE CUDA/GPU Diagnostic and Fix Script"
echo "=========================================="
echo ""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    local status=$1
    local message=$2
    if [ "$status" = "OK" ]; then
        echo -e "${GREEN}✓${NC} $message"
    elif [ "$status" = "WARNING" ]; then
        echo -e "${YELLOW}⚠${NC} $message"
    elif [ "$status" = "ERROR" ]; then
        echo -e "${RED}✗${NC} $message"
    else
        echo "  $message"
    fi
}

# Step 1: Check NVIDIA driver
echo "Step 1: Checking NVIDIA driver..."
echo "-----------------------------------"

if command -v nvidia-smi &> /dev/null; then
    print_status "INFO" "nvidia-smi found"
    echo "Running nvidia-smi..."
    nvidia-smi || print_status "ERROR" "nvidia-smi failed"
    echo ""

    # Check driver version
    DRIVER_VERSION=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null || echo "N/A")
    print_status "INFO" "Driver version: $DRIVER_VERSION"
else
    print_status "ERROR" "nvidia-smi not found - NVIDIA driver not installed"
fi
echo ""

# Step 2: Check NVML library
echo "Step 2: Checking NVML library..."
echo "-----------------------------------"

if [ -f /proc/driver/nvidia/version ]; then
    print_status "INFO" "NVIDIA driver version file found"
    cat /proc/driver/nvidia/version
    echo ""
else
    print_status "WARNING" "NVIDIA driver version file not found"
fi
echo ""

# Step 3: Check CUDA toolkit
echo "Step 3: Checking CUDA toolkit..."
echo "-----------------------------------"

if command -v nvcc &> /dev/null; then
    print_status "INFO" "nvcc found"
    NVCC_VERSION=$(nvcc --version | grep "release" | sed 's/.*release //' | sed 's/,.*//')
    print_status "INFO" "CUDA toolkit version: $NVCC_VERSION"
else
    print_status "WARNING" "nvcc not found - CUDA toolkit may not be installed"
fi
echo ""

# Step 4: Check PyTorch CUDA availability
echo "Step 4: Checking PyTorch CUDA availability..."
echo "-----------------------------------"

if [ -d ".venv" ]; then
    source .venv/bin/activate
    print_status "INFO" "Virtual environment activated"

    python -c "
import torch
print('PyTorch version:', torch.__version__)
print('CUDA compiled version:', torch.version.cuda)
print('cuDNN version:', torch.backends.cudnn.version())
print('CUDA available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('CUDA device count:', torch.cuda.device_count())
    print('CUDA device name:', torch.cuda.get_device_name(0))
" 2>&1 || print_status "ERROR" "PyTorch CUDA check failed"
else
    print_status "WARNING" "Virtual environment not found"
fi
echo ""

# Step 5: Check for version mismatch
echo "Step 5: Checking for version mismatch..."
echo "-----------------------------------"

if command -v nvidia-smi &> /dev/null; then
    nvidia-smi 2>&1 | grep -i "mismatch" && print_status "ERROR" "Driver/library version mismatch detected" || print_status "OK" "No version mismatch detected"
fi
echo ""

# Step 6: Provide fix recommendations
echo "=========================================="
echo "FIX RECOMMENDATIONS"
echo "=========================================="
echo ""

print_status "INFO" "If you see a driver/library version mismatch:"
echo "  1. Update NVIDIA driver to match CUDA 13.0"
echo "  2. For RTX 4080, download driver from:"
echo "     https://www.nvidia.com/Download/index.aspx"
echo "  3. Select: RTX 4080, Linux 64-bit, CUDA 13.0"
echo "  4. Install the driver"
echo "  5. Reboot the system"
echo ""

print_status "INFO" "If CUDA is not available in PyTorch:"
echo "  1. Ensure NVIDIA driver is installed and working"
echo "  2. Verify CUDA toolkit is installed"
echo "  3. Reinstall PyTorch with CUDA support:"
echo "     pip install torch --index-url https://download.pytorch.org/whl/cu130"
echo ""

print_status "INFO" "After fixing the issue:"
echo "  1. Run this script again to verify"
echo "  2. Run: python tests/test_stage_performance.py"
echo "  3. Check logs for 'gliner_model_loaded_on_gpu'"
echo ""

echo "=========================================="
echo "DIAGNOSTIC COMPLETE"
echo "=========================================="
