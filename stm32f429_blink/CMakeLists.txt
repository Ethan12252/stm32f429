cmake_minimum_required(VERSION 3.20)
project(stm32f429_blink C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

add_executable(blink.elf
    startup.c
    main.c
)

target_compile_options(blink.elf PRIVATE
    -mcpu=cortex-m4
    -mthumb
    -mfpu=fpv4-sp-d16
    -mfloat-abi=soft
    -O2
    -ffreestanding
    -fno-tree-loop-distribute-patterns
    -ffunction-sections
    -fdata-sections
    -Wall
    -Wextra
)

target_link_options(blink.elf PRIVATE
    -mcpu=cortex-m4
    -mthumb
    -mfloat-abi=soft
    -T${CMAKE_CURRENT_SOURCE_DIR}/stm32f429zi.ld
    -nostdlib
    -Wl,--gc-sections
    -Wl,-Map=${CMAKE_CURRENT_BINARY_DIR}/blink.map
)

add_custom_command(TARGET blink.elf POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O binary $<TARGET_FILE:blink.elf> ${CMAKE_CURRENT_BINARY_DIR}/blink.bin
    COMMAND ${CMAKE_SIZE} $<TARGET_FILE:blink.elf>
    COMMENT "Generating blink.bin and printing size"
)
