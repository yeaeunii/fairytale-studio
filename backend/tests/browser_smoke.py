"""Manual UI smoke run against an isolated local server."""
from playwright.sync_api import sync_playwright


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        page.get_by_role("heading", name="이야기를 담는 공간").wait_for()
        page.get_by_role("button", name="새 프로젝트").click()
        page.get_by_placeholder("어떤 이야기를 들려주실 건가요?").fill("브라우저 확인용 동화")
        page.get_by_role("button", name="프로젝트 만들기", exact=True).click()
        page.get_by_text("새 프로젝트를 저장했습니다.").wait_for()
        page.get_by_role("button", name="장면 편집").click()
        page.get_by_role("button", name="장면 추가").click()
        page.get_by_role("button", name="원고·설정 저장").click()
        page.get_by_text("저장했습니다.").wait_for()
        page.get_by_role("button", name="영상 제작").click()
        page.get_by_role("heading", name="영상 만들기").wait_for()
        assert not errors, errors
        browser.close()
        print("browser smoke passed")


if __name__ == "__main__":
    main()
