@echo off
rem Build inkling-fast (hridaya423/llama.cpp, branch inkling-fast) with CUDA 12.9 and Ninja.
rem Edit the 4 values below for your PC. ARCH: 89 = RTX 40, 86 = RTX 30, 120 = RTX 50 (check: nvidia-smi --query-gpu=compute_cap --format=csv).
set "BUILDTOOLS=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools"
set "CUDA=D:\build\cuda\12.9"
set "SRC=D:\build\llama.cpp-inkling-fast"
set "ARCH=89"

call "%BUILDTOOLS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "CUDA_PATH=%CUDA%"
set "PATH=%CUDA%\bin;%BUILDTOOLS%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;%BUILDTOOLS%\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;%PATH%"
cd /d "%SRC%" || exit /b 1
echo [%date% %time%] configure
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=%ARCH% "-DCUDAToolkit_ROOT=%CUDA%" "-DCMAKE_CUDA_COMPILER=%CUDA%\bin\nvcc.exe" -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF || exit /b 2
echo [%date% %time%] build
cmake --build build --config Release -j %NUMBER_OF_PROCESSORS% --target llama-quantize llama-server llama-cli || exit /b 3
echo [%date% %time%] done
