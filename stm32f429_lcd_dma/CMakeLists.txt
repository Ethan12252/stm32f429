cmake_minimum_required(VERSION 3.20)
project(stm32f429_lcd_dma C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

add_executable(lcd_dma.elf
    startup.c
    main.c
)

target_include_directories(lcd_dma.elf PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/../cmsis/Include
)

target_compile_definitions(lcd_dma.elf PRIVATE
    STM32F429xx
)

target_compile_options(lcd_dma.elf PRIVATE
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

target_link_options(lcd_dma.elf PRIVATE
    -mcpu=cortex-m4
    -mthumb
    -mfloat-abi=soft
    -T${CMAKE_CURRENT_SOURCE_DIR}/stm32f429zi.ld
    -nostdlib
    -Wl,--gc-sections
    -Wl,-Map=${CMAKE_CURRENT_BINARY_DIR}/lcd_dma.map
)

add_custom_command(TARGET lcd_dma.elf POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O binary $<TARGET_FILE:lcd_dma.elf> ${CMAKE_CURRENT_BINARY_DIR}/lcd_dma.bin
    COMMAND ${CMAKE_SIZE} $<TARGET_FILE:lcd_dma.elf>
    COMMENT "Generating lcd_dma.bin and printing size"
)
