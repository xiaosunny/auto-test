"""Bug复现脚本 - 并发文件操作测试"""

import os
import sys
import threading
import time
import random

# 测试目录
BASE_DIRS = [
    '/mnt/disk0/minimax/client/bug-26-03-18-14-29-54_29_0/bug_test',
    '/mnt/disk0/minimax/client/bug-26-03-18-14-29-54_29_1/bug_test',
    '/mnt/disk0/minimax/client/bug-26-03-18-14-29-54_292/bug_test',
]

NUM_THREADS_PER_DIR = 10
NUM_OPERATIONS = 7000
FILE_SIZE = 2 * 1024 * 1024  # 2MB

# 全局停止信号
stop_event = threading.Event()
error_lock = threading.Lock()
error_info = {'filename': None, 'operation': None, 'time': None}


def ensure_dir_exists(directory):
    """确保目录存在"""
    if not os.path.exists(directory):
        os.makedirs(directory, exist_ok=True)


def worker(thread_id, directory):
    """工作线程函数"""
    thread_num = thread_id + 1  # 线程号从1开始

    for index in range(1, NUM_OPERATIONS + 1):
        # 检查是否需要停止
        if stop_event.is_set():
            return

        original_filename = f'thread_{thread_num}_{index}.tmp'
        renamed_filename = f'thread_{thread_num}_{index}_rename.tmp'
        original_path = os.path.join(directory, original_filename)
        renamed_path = os.path.join(directory, renamed_filename)

        try:
            # 1. 创建文件并写入2M随机内容
            with open(original_path, 'wb') as f:
                f.write(os.urandom(FILE_SIZE))

            # 2. 重命名文件
            os.rename(original_path, renamed_path)

        except Exception as e:
            with error_lock:
                error_info['filename'] = original_path
                error_info['operation'] = 'create/rename'
                error_info['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
                error_info['error'] = str(e)
            stop_event.set()
            return


def cleanup_files_by_pattern(directory, dir_idx):
    """根据固定格式直接删除文件，不扫描目录"""
    if not os.path.exists(directory):
        return

    # 线程号范围: dir_idx * 10 到 dir_idx * 10 + 9
    start_thread = dir_idx * NUM_THREADS_PER_DIR

    for thread_offset in range(NUM_THREADS_PER_DIR):
        thread_id = start_thread + thread_offset
        for file_idx in range(1, NUM_OPERATIONS + 1):
            if stop_event.is_set():
                return
            filename = f"thread_{thread_id}_{file_idx}_rename.tmp"
            filepath = os.path.join(directory, filename)
            try:
                if os.path.exists(filepath):
                    os.remove(filepath)
            except Exception as e:
                with error_lock:
                    error_info['filename'] = filepath
                    error_info['operation'] = 'cleanup'
                    error_info['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
                    error_info['error'] = str(e)
                stop_event.set()
                return


def cleanup_files(directory):
    """清理目录下的所有文件"""
    if not os.path.exists(directory):
        return

    # 尝试直接按模式删除
    max_retries = 3
    for attempt in range(max_retries):
        try:
            # 尝试找到 dir_idx
            dir_idx = None
            for idx, d in enumerate(BASE_DIRS):
                if d == directory:
                    dir_idx = idx
                    break

            if dir_idx is not None:
                cleanup_files_by_pattern(directory, dir_idx)
                return
            else:
                # 如果找不到索引，使用旧方法
                raise ValueError("Directory not in BASE_DIRS")
        except Exception:
            # 回退到扫描方式
            pass

    # 回退方法：使用 os.walk 避免 scandir 问题
    for attempt in range(max_retries):
        try:
            for root, dirs, files in os.walk(directory):
                for filename in files:
                    if stop_event.is_set():
                        return
                    filepath = os.path.join(root, filename)
                    try:
                        os.remove(filepath)
                    except Exception as e:
                        with error_lock:
                            error_info['filename'] = filepath
                            error_info['operation'] = 'cleanup'
                            error_info['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
                            error_info['error'] = str(e)
                        stop_event.set()
                        return
            return
        except OSError as e:
            if attempt < max_retries - 1:
                print(f"Warning: cleanup_files 第 {attempt + 1} 次尝试失败: {e}, 重试中...")
                time.sleep(1)
            else:
                with error_lock:
                    error_info['filename'] = directory
                    error_info['operation'] = 'cleanup'
                    error_info['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
                    error_info['error'] = str(e)
                stop_event.set()
                return


def wait_for_threads(threads):
    """等待所有线程完成"""
    for t in threads:
        t.join()


def main():
    """主函数"""
    print(f"开始bug复现测试...")
    print(f"开始时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"线程数: {len(BASE_DIRS) * NUM_THREADS_PER_DIR}")
    print(f"每个线程操作次数: {NUM_OPERATIONS}")
    print(f"文件大小: {FILE_SIZE // (1024 * 1024)}MB")
    print("-" * 50)

    # 测试开始前先清理 BASE_DIRS
    print("清理测试目录...")
    for directory in BASE_DIRS:
        cleanup_files(directory)
    print("清理完成")
    print("-" * 50)

    iteration = 0
    while not stop_event.is_set():
        iteration += 1
        print(f"\n=== 第 {iteration} 轮 ===")

        # 确保目录存在
        for directory in BASE_DIRS:
            ensure_dir_exists(directory)

        # 重置停止事件
        stop_event.clear()

        # 创建并启动线程
        threads = []
        for dir_idx, directory in enumerate(BASE_DIRS):
            for thread_offset in range(NUM_THREADS_PER_DIR):
                thread_id = dir_idx * NUM_THREADS_PER_DIR + thread_offset
                t = threading.Thread(target=worker, args=(thread_id, directory))
                threads.append(t)
                t.start()

        # 等待所有线程完成
        wait_for_threads(threads)

        # 检查是否有错误
        if stop_event.is_set():
            print(f"\n!!! 发生错误，停止测试 !!!")
            print(f"错误文件: {error_info.get('filename')}")
            print(f"错误操作: {error_info.get('operation')}")
            print(f"错误时间: {error_info.get('time')}")
            print(f"错误信息: {error_info.get('error')}")
            sys.exit(1)

        print(f"所有线程完成，开始清理文件...")

        # 清理文件
        for directory in BASE_DIRS:
            cleanup_files(directory)
            if stop_event.is_set():
                print(f"\n!!! 清理文件时发生错误，停止测试 !!!")
                print(f"错误文件: {error_info.get('filename')}")
                print(f"错误操作: {error_info.get('operation')}")
                print(f"错误时间: {error_info.get('time')}")
                print(f"错误信息: {error_info.get('error')}")
                sys.exit(1)

        print(f"清理完成，等待1秒后开始下一轮...")
        time.sleep(1)

    print("\n测试异常退出")


if __name__ == '__main__':
    main()
