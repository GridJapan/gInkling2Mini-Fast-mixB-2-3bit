@echo off
call "C:\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "CUDA_PATH=U:\build\cuda\12.9"
set "PATH=U:\build\cuda\12.9\bin;C:\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;C:\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;%PATH%"
cd /d U:\build\llama.cpp-inkling-fast
echo [%date% %time%] configure
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89 -DCUDAToolkit_ROOT=U:/build/cuda/12.9 -DCMAKE_CUDA_COMPILER=U:/build/cuda/12.9/bin/nvcc.exe -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF || exit /b 2
echo [%date% %time%] build
cmake --build build --config Release -j 20 --target llama-quantize llama-server llama-cli || exit /b 3
echo [%date% %time%] done
