import os

def generate_project_paths(output_filename="project_paths.md"):
    # 1. 自動定位專案根目錄
    # __file__ 代表當前腳本的相對/絕對路徑
    # os.path.abspath(__file__) 取得絕對路徑
    # os.path.dirname(...) 取得該腳本所在的資料夾路徑，即專案根目錄
    root_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 2. 取得專案根目錄的資料夾名稱 (例如：nlweb-intern)
    project_name = os.path.basename(root_dir)

    # 3. 設定要排除的目錄，避免將無關的快取與環境變數檔案列入
    ignore_dirs = {'.git', '__pycache__', '.venv', 'venv', '.vscode', '.idea', 'node_modules'}

    output_lines = []

    # 4. 走訪整個目錄結構
    for dirpath, dirnames, filenames in os.walk(root_dir):
        # 原地修改 dirnames 列表，過濾掉不需要掃描的資料夾
        dirnames[:] = [d for d in dirnames if d not in ignore_dirs]

        for filename in filenames:
            # 避免將這支腳本自己，以及即將產出的 md 檔案也記錄進去
            if filename == output_filename or filename == os.path.basename(__file__):
                continue

            # 取得檔案的絕對路徑
            full_path = os.path.join(dirpath, filename)
            
            # 計算相對於專案根目錄的相對路徑
            relative_path = os.path.relpath(full_path, root_dir)

            # 將「專案名稱」與「相對路徑」拼接並統一斜線
            formatted_path = os.path.join(project_name, relative_path).replace('\\', '/')
            
            # 【修改處】改用 Markdown 清單格式與行內程式碼區塊
            output_lines.append(f"- `{formatted_path}`")

    # 5. 將結果寫入 Markdown 檔案
    output_filepath = os.path.join(root_dir, output_filename)
    with open(output_filepath, 'w', encoding='utf-8') as f:
        # 【修改處】加入 Markdown 文件的標題
        f.write(f"# {project_name} 專案檔案結構\n\n")
        for line in output_lines:
            f.write(line + '\n')

    print(f"V 專案結構已成功掃描並輸出至：{output_filepath}")
    print(f"共計寫入 {len(output_lines)} 筆檔案路徑。")

if __name__ == "__main__":
    generate_project_paths()