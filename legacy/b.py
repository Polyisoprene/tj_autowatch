import uuid  
import httpx
import time
import re
import ddddocr
import json
from os import path, getcwd
from playwright.sync_api import sync_playwright

class AutoWatch:  
    def __enter__(self):  
        self.playwright = sync_playwright().start()  
        self.browser = self.playwright.chromium.launch(channel="msedge",headless=False) 
        self.context = self.browser.new_context()  
        self.page = self.context.new_page()  
        return self

    def __init__(self,usrname,passwd):
        self.usrname = usrname
        self.passwd = passwd
        self.cookies = {}
        self.token = None
        self.signid = None
        self.plan_type = {"公需课":"77_8","专业课":"77_11","职业资格":"77_25"}
    
    def __exit__(self, exc_type, exc_val, exc_tb):  
        # 关闭页面、上下文和浏览器  
        if hasattr(self, 'page'):  
            self.page.close()  
        if hasattr(self, 'context'):  
            self.context.close()  
        if hasattr(self, 'browser'):  
            self.browser.close()  
        # 停止Playwright实例  
        self.playwright.stop() 

    def start(self,plan_type:str,plan_name:str,year:int = None):
        try:
            self.getToken()
        except Exception as e:
            print(e)
            return
        try:
            trainplanId = self.get_trainplanId(plan_type,plan_name,year)
            if trainplanId is None:
                print("未找到对应课程")
                return
            self.page.goto(f"https://gp.chinahrt.com/index.html#/v_selected_course?trainplanId={trainplanId}&platformId=77&hidePlanEndDate=false")
        except Exception as e:
            print(e)
            return
        course_id_list = self.get_all_coursId(trainplanId)
        
        watch_location = []
        for i in course_id_list:
            result = self.get_watch_list(i,trainplanId)
            if result is not None:
                watch_location.append(result)
        if not watch_location:
            print("没有需要观看的课程")
            return
        
        for i in watch_location:
            signd_id = None
            def a(response):
                nonlocal signd_id
                if "/videoPlay/playEncrypt" in response.url and response.status==200:
                    pattern = r'attrset\.signId\s*=\s*"([a-fA-F0-9]{32})"'
                    matches = re.findall(pattern, response.text())
                    print(matches[0])
                    signd_id = matches[0]
            self.page.on("response",a)
            self.page.goto(f"https://gp.chinahrt.com/index.html#/v_video?platformId=77&trainplanId={trainplanId}&courseId={i["watch_id"]}&sectionId={i["sectionId"]}",wait_until="domcontentloaded")
            time.sleep(5)
            while True:
                result, play_po= self.check_finished(i["courseId"],trainplanId)
                if result:
                    break
                if play_po is not None and signd_id is not None:
                    study_time = play_po[1]
                    totle_time = play_po[0]
                    self.flash_play(signd_id,study_time,totle_time)
                try:
                    self.check_play()
                except:
                    print(1)
                time.sleep(30)
                
    def flash_play(self,token,study_time,totle_time):

        print(self.cookies)
        current_token = token
        headers = {
        "cookie": f"JSESSIONID={self.cookies["JSESSIONID"]}",
        "host":"videoadmin.chinahrt.com",
        "origin":"https://videoadmin.chinahrt.com",
        "user-agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0",
        "x-requested-with":"XMLHttpRequest"
        }
        url = "https://videoadmin.chinahrt.com/videoPlay/takeRecordByToken"
        for i in range(int(study_time),int(totle_time+30),30):
            data = {
                "token":current_token,
                "time":i
            }

            
            result = httpx.post(headers=headers,json=json.dumps(data),url=url)
            print(result.json())
            if result.json()["data"] != current_token:
                current_token = result.json()["data"]
            time.sleep(1)
                
            

    def check_play(self):
        try:
            frame_element = self.page.query_selector('#iframe')
            frame = frame_element.content_frame()
            result1 = frame.query_selector('//*[@id="video"]/div/div[18]/canvas')
            result2 = frame.wait_for_selector('//*[@id="video"]/div/div[10]/canvas',state="attached")
            if result1 and result1.is_visible() and result1.is_enabled():
                result1.click()
            if result2 and result2.is_visible() and result2.is_enabled():
                time.sleep(5)
                result2.click()
                print("点击播放按钮")
        except Exception as e:
            print(e)

    def check_finished(self,course_id,trainplanId):
        current = None
        data = self.get_course_detail(course_id,trainplanId)
        if data is None:
            print("获取信息失败")
            return False,current
        current_url = self.page.url
        current_section =  re.search(r"sectionId=([^&]+)", current_url).group(1)
        a= data["course"]["chapter_list"][-1]["section_list"][-1]["total_time"]
        b = data["course"]["chapter_list"][-1]["section_list"][-1]["study_time"]
        if a == b:
            print(f"{course_id}播放结束")
            return True,current
        for chapter_index in range(len(data["course"]["chapter_list"])):
            chapter = data["course"]["chapter_list"][chapter_index]
            for i in range(len(chapter["section_list"])):
                if chapter["section_list"][i]["id"] == current_section:
                    current = [chapter["section_list"][i]["total_time"],chapter["section_list"][i]["study_time"]]
                    print(f"当前正在观看：{chapter["section_list"][i]["name"]}   学习进度：{chapter["section_list"][i]["studyTimeStr"]}/{chapter["section_list"][i]["total_time_str"]}")
                    if chapter["section_list"][i]["study_status"]=="已学完":
                        if i == len(chapter["section_list"]):
                            next_section = data["course"]["chapter_list"][chapter_index+1]["section_list"][0]["id"]
                        else:
                            next_section = chapter["section_list"][i+1]["id"]
                        new_url = re.sub(r"(sectionId=)[^&]*", f"sectionId={next_section }",current_url)
                        self.page.goto(new_url)
                        print("切换下一集")
        return False,current

    def getToken(self):
        self.page.goto('https://gp.chinahrt.com/',wait_until="networkidle")
        self.page.get_by_placeholder("账号").fill(self.usrname)
        self.page.get_by_placeholder("密码").fill(self.passwd)
        img = self.page.get_by_alt_text("验证码")
        captcha = img.screenshot()
        print(path.join(getcwd(),"common_old.onnx"))
        ocr = ddddocr.DdddOcr(show_ad=False)
        res = ocr.classification(captcha)
        old_title = self.page.title()
        self.page.get_by_placeholder("验证码").fill(res)
        self.page.get_by_role("button", name=re.compile("登录", re.IGNORECASE)).click()
        new_title = self.page.title()
        while old_title == new_title:
            self.page.get_by_text("换一张").click()
            img = self.page.get_by_alt_text("验证码")
            img.screenshot(path="1.png")
            ocr = ddddocr.DdddOcr()
            with open("1.png","rb") as f:
                img_b = f.read()
            res = ocr.classification(img_b)
            self.page.get_by_placeholder("验证码").fill(res)
            self.page.get_by_role("button", name=re.compile("登录", re.IGNORECASE)).click()
            new_title = self.page.title()
            time.sleep(4)
        time.sleep(1)
        handle = self.page.evaluate_handle('sessionStorage.getItem("jwtToken")')  
        self.token = handle.json_value()
        cookies = self.context.cookies()
        for cookie in cookies:
            self.cookies[cookie["name"]]   = cookie["value"]  
  
    def get_trainplanId(self,plan_type:str,plan_name:str,year:int = None):
        """get trainplanId

        Args:
            plan_type (str): 公需课、专业课、职业资格
            plan_name (str): plan_name
            year (int): course year
        """
        if year is None:
            current_timestamp = time.time()  
            current_struct_time = time.localtime(current_timestamp)    
            year = current_struct_time.tm_year
        url = "https://gp.chinahrt.com/gp6/lms/stu/trainplan/list"  
        params = {
        "isFinish":0,
        "pageSize":5,
        "curPage":1,
        "trainplanType":self.plan_type[plan_type],
        "year":year,
        "sortIsYear":1,
        "t":uuid.uuid4(),
        "platformId":77
    }
        headers = {
        "user-agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
        "host":"gp.chinahrt.com",
        "hrttoken":self.token,
    }
        response = httpx.get(url,headers=headers,params=params,cookies=self.cookies)
        try:
            all_data = response.json()["data"]["listData"]
            for i in all_data:
                if i["name"] == plan_name:
                    return i["id"]
            return None
        except Exception as e:
            print(e)

    def get_all_coursId(self,trainplanId):
        url = "https://gp.chinahrt.com/gp6/lms/stu/trainplanCourseHandle/selected_course"
        page = 1
        params = {
            "trainplanId":trainplanId,
            "platformId":77,
            "curPage":page,
            "pageSize":12,
            "selectCourseClassId":"",
            "classType":"",
            "learnFinish":0,
            "sortField":1,
            "sortType":"DESC",
            "t":uuid.uuid4(),
        }
        headers = {
        "user-agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
        "host":"gp.chinahrt.com",
        "hrttoken":self.token,
        }
        try:
            response = httpx.get(url,params=params,headers=headers,cookies=self.cookies)
            data = response.json()["data"]
            course_list = data["courseStudyList"]
            totalCount  = data["totalCount"]
            course_id_list = []
            for i in course_list:
                course_id_list.append(i["courseId"])
            if totalCount>12:
                full_pages = totalCount // 12       
                if totalCount % 12 != 0:  
                    full_pages += 1
                for i in range(2,full_pages+1):
                    params["curPage"] = i
                    response = httpx.get(url,params=params,headers=headers,cookies=self.cookies)
                    data = response.json()["data"]
                    course_list = data["courseStudyList"]
                    for i in course_list:
                        course_id_list.append(i["courseId"])
            return course_id_list
        except Exception as e:
            print(e)
            return None
    
    def get_watch_list(self,courseId,trainplanId):
        try:
            data = self.get_course_detail(courseId,trainplanId)
            for i in data["course"]["chapter_list"]:
                    for j in i["section_list"]:
                        if j["total_time"] != j["study_time"]:
                            return {"courseId":courseId,"sectionId":j["id"],"watch_id":i["id"]}
            return None
        except Exception as e:
            print(f"Failed to get watch_list:{e}")
            return None

    def get_course_detail(self,courseId,trainplanId):
        url = "https://gp.chinahrt.com/gp6/lms/stu/course/courseDetail"
        params = {
            "courseId":courseId,
            "trainplanId":trainplanId,
            "platformId":77,
            "t":uuid.uuid4()
        }
        headers = {
        "user-agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
        "host":"gp.chinahrt.com",
        "hrttoken":self.token,
        }
        
        try:
            response = httpx.get(url,headers=headers,params=params,cookies=self.cookies)
            result = response.json()
            return result["data"]
        except Exception as e:
            print(f"Failed to get course detail:{e}")
            return None
        


  

if __name__ == "__main__":
    config_path = path.join(getcwd(),"config.json")
    if not path.exists(config_path):
        config = {"usrname":"","passwd":"","plan_type":"","course_name":"","year":""}
        with open(config_path,"w",encoding="utf8") as f:
            f.write(json.dumps(config,ensure_ascii=False))
        print("请在当前目录下的config.json内填入:\n用户名、密码、课程类型(如：公需课)、课程所在年份\n课程名称（如：2025年天津市专业技术人员继续教育网公需课学习计划）后重新启动本程序")
        input("\n按任意键退出")
    else:
        with open(config_path,"r",encoding="utf8") as f:
            config = json.loads(f.read())
        with AutoWatch(config["usrname"],config["passwd"]) as watcher:
            watcher.start(config["plan_type"],config["course_name"],int(config["year"]))


