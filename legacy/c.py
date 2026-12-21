import json
import time
import httpx
from bs4 import BeautifulSoup
import asyncio
from loguru import logger



class QrCode:
    def __init__(self):
        self.code_list = []
        self.endIndex = 0
        self.headers = {
        "user-agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.0",
        "origin":"http://serv.tju.edu.cn",
        "host":"serv.tju.edu.cn"
        }
    

    async def run(self):
        tasks = []
        for i in range(4951983,4952283):
            tasks.append(self.get_verify_code(i))
        await asyncio.gather(*tasks)
        with open("recode.js","w",encoding="utf8") as f:
            f.write(json.dumps(self.code_list,ensure_ascii=False))

    async def get_expire_time(self,code,index):
        param = {
            "code":code
        }
        url = "http://serv.tju.edu.cn/verifyqr/access"
        try:
            response = httpx.get(url = url,headers= self.headers,params=param)
            soup = BeautifulSoup(response.text, 'lxml')
            result = soup.find_all(class_="visitor-content")
            if not result:
                logger.info(f"无访问码:{str(index)}")
                return
            if "至" not in result[1].get_text():
                logger.info(f"({str(index)}){result[0].get_text()}      {result[5].get_text()}      单日访问码，跳过")
                return
            logger.info(f"({str(index)}){result[0].get_text()}        {result[5].get_text()}      {result[1].get_text()}")
            self.code_list.append({"name":result[0].get_text(),"index":index,"time":result[1].get_text(),"company_name":result[5].get_text(),"code":f"http://serv.tju.edu.cn/verifyqr/access?code={code}"})
            time.sleep(1)
        except Exception as e:
            logger.error(e)
        



    async def get_verify_code(self,index):
        data = {
        "appid":"22ef677c95825d5bdd7de1eb5d959b22",
        "data":index
        }
        code_url = "http://serv.tju.edu.cn/visitor/generate"
        try:
            response = httpx.post(headers=self.headers,url=code_url,data=data)
            content = response.json()["content"]
            await self.get_expire_time(content,index)
        except Exception as e:
            logger.error(e)

            

if __name__ == "__main__":
    coder = QrCode()
    asyncio.run(coder.run())

    
