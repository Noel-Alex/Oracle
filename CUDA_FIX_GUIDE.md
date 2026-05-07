# CUDA/GPU Fix Guide for ORACLE

## Issue Summary

The ORACLE ingestion pipeline is blocked by a CUDA/GPU configuration issue. PyTorch cannot access the GPU due to a driver/library version mismatch.

## Diagnostic Results

### System Information
- **GPU:** RTX 4080
- **Python:** 3.12.13
- **PyTorch:** 2.11.0+cu130 (compiled for CUDA 13.0)
- **CUDA compiled version:** 13.0
- **cuDNN version:** 91900

### Current Status
- **NVIDIA driver version:** 580.142
- **NVML library version:** 580.159
- **CUDA available:** False ❌
- **Error:** `Error 804: forward compatibility was attempted on non supported HW`

### Root Cause
The NVIDIA driver version (580.142) is incompatible with CUDA 13.0. The driver needs to be updated to at least version 580.159 to support CUDA 13.0.

## Performance Impact

### Current Performance (CPU)
- **Entity extraction:** 0.799 chunks/second
- **Embeddings:** 47.96 chunks/second
- **Overall:** 1+ docs/second

### Expected Performance (GPU)
- **Entity extraction:** 650+ chunks/second (**813x improvement**)
- **Embeddings:** 3,500+ chunks/second (**73x improvement**)
- **Overall:** 10+ docs/second (**10x improvement**)

## Fix Instructions

### Step 1: Download NVIDIA Driver

1. Go to NVIDIA Driver Downloads: https://www.nvidia.com/Download/index.aspx

2. Select the following options:
   - **Product Type:** GeForce
   - **Product Series:** GeForce RTX 40 Series
   - **Product:** RTX 4080
   - **Operating System:** Linux 64-bit
   - **Download Type:** CUDA 13.0
   - **Language:** English

3. Click "Search" and download the latest driver (version 580.159 or higher)

### Step 2: Install NVIDIA Driver

#### Option A: Using NVIDIA's .run file (Recommended)

```bash
# Navigate to download directory
cd ~/Downloads

# Make the installer executable
chmod +x NVIDIA-Linux-x86_64-580.159.run

# Stop any running NVIDIA processes
sudo systemctl stop lightdm  # or gdm, sddm depending on your display manager

# Run the installer
sudo ./NVIDIA-Linux-x86_64-580.159.run

# Follow the on-screen instructions
# - Accept the license agreement
# - Select "Yes" to install the driver
# - Select "No" to register the kernel module sources (unless you need them)
# - Select "Yes" to update X configuration

# Reboot the system
sudo reboot
```

#### Option B: Using package manager (if available)

```bash
# For Ubuntu/Debian
sudo apt update
sudo apt install nvidia-driver-580

# For Fedora/RHEL
sudo dnf install kmod-nvidia-580.xx

# Reboot the system
sudo reboot
```

### Step 3: Verify Installation

After reboot, verify the installation:

```bash
# Check NVIDIA driver
nvidia-smi

# Expected output:
# - Driver version: 580.159 or higher
# - CUDA version: 13.0 or higher
# - GPU: RTX 4080 listed
```

### Step 4: Verify CUDA in PyTorch

```bash
# Navigate to ORACLE project
cd ~/Documents/hermes-projects/oracle

# Activate virtual environment
source .venv/bin/activate

# Check CUDA availability
python -c "import torch; print('CUDA available:', torch.cuda.is_available())"

# Expected output:
# CUDA available: True

# Check GPU details
python -c "import torch; print('GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'N/A')"

# Expected output:
# GPU: NVIDIA GeForce RTX 4080
```

### Step 5: Test GPU Performance

```bash
# Navigate to ORACLE project
cd ~/Documents/hermes-projects/oracle

# Activate virtual environment
source .venv/bin/activate

# Run stage performance test
python tests/test_stage_performance.py test_corpus/sample_text.txt

# Check logs for:
# - "gliner_model_loaded_on_gpu"
# - Entity extraction throughput: 650+ chunks/second
# - Embedding throughput: 3,500+ chunks/second
```

### Step 6: Run Comprehensive E2E Test

```bash
# Navigate to ORACLE project
cd ~/Documents/hermes-projects/oracle

# Activate virtual environment
source .venv/bin/activate

# Run comprehensive E2E test
python tests/test_comprehensive_e2e.py

# Expected results:
# - All files processed successfully
# - Entity extraction: 650+ chunks/second
# - Embeddings: 3,500+ chunks/second
# - Overall: 10+ docs/second
```

## Troubleshooting

### Issue: nvidia-smi still shows version mismatch

**Solution:**
```bash
# Remove old NVIDIA packages
sudo apt remove --purge nvidia* libnvidia*

# Reboot
sudo reboot

# Reinstall driver
sudo ./NVIDIA-Linux-x86_64-580.159.run

# Reboot again
sudo reboot
```

### Issue: CUDA still not available in PyTorch

**Solution:**
```bash
# Reinstall PyTorch with CUDA support
pip uninstall torch torchvision torchaudio
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130

# Verify
python -c "import torch; print('CUDA available:', torch.cuda.is_available())"
```

### Issue: GLiNER still running on CPU

**Solution:**
```bash
# Check GLiNER logs
python tests/test_stage_performance.py test_corpus/sample_text.txt 2>&1 | grep gliner

# Expected output:
# gliner_model_loaded_on_gpu

# If still on CPU, check entity_extraction.py configuration
# Ensure device is set to 'cuda' in config files
```

## Verification Checklist

After completing the fix, verify the following:

- [ ] NVIDIA driver version is 580.159 or higher
- [ ] `nvidia-smi` runs without errors
- [ ] CUDA is available in PyTorch (`torch.cuda.is_available()` returns True)
- [ ] GLiNER model loads on GPU (check logs for "gliner_model_loaded_on_gpu")
- [ ] Entity extraction throughput ≥ 650 chunks/second
- [ ] Embedding throughput ≥ 3,500 chunks/second
- [ ] Overall throughput ≥ 10 docs/second
- [ ] All E2E tests pass

## Expected Performance Gains

Once CUDA is fixed, expect the following improvements:

| Stage | Current (CPU) | Expected (GPU) | Improvement |
|-------|--------------|----------------|-------------|
| Entity Extraction | 0.799 chunks/second | 650+ chunks/second | **813x faster** |
| Embeddings | 47.96 chunks/second | 3,500+ chunks/second | **73x faster** |
| Overall | 1+ docs/second | 10+ docs/second | **10x faster** |

## Next Steps After Fix

1. **Update urgent_tasks.md**
   - Mark Task 4.6 (Fix CUDA/GPU Configuration) as COMPLETE
   - Mark Task 4.7 (Validate GPU Performance) as COMPLETE
   - Update performance results

2. **Test batch size 256**
   - Update batch sizes to 256
   - Run performance tests
   - Compare with batch size 128

3. **Optimize further**
   - Tune batch sizes based on GPU performance
   - Document final configuration
   - Create GPU performance baseline

## Support

If you encounter issues:

1. Check NVIDIA forums: https://forums.developer.nvidia.com/
2. Check PyTorch CUDA installation guide: https://pytorch.org/get-started/locally/
3. Check CUDA documentation: https://docs.nvidia.com/cuda/

## Summary

**Status:** 🔴 CRITICAL - NVIDIA driver needs update
**Action Required:** Update NVIDIA driver to version 580.159 or higher
**Expected Impact:** 813x improvement for entity extraction, 73x for embeddings
**Time Estimate:** 15-30 minutes (including reboot)

Once the driver is updated and CUDA is working, the ORACLE pipeline will achieve production-ready throughput targets.
