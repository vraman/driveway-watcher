import asyncio
import logging
import pandas as pd
from googletrans import Translator

logger = logging.getLogger(__name__)

# Wrap your existing logic in an async function
async def main():

    # load CSV
    df = pd.read_csv("class_list.csv", header=0, encoding="utf-8")

    # get class names from columns
    classes = list(df.columns)
    if "ID" in classes:
        classes.remove("ID")

    translator = Translator()

    translated = {}

    for name in classes:
        # translate Korean → English
        # print(name)
        result = await translator.translate(name, src="ko", dest="en")
        translated[name] = result.text

    # save JSON
    import json
    with open("translated_classes.json", "w") as f:
        json.dump(translated, f, indent=2, ensure_ascii=False)

    logger.info("Done. Saved translated_classes.json")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    asyncio.run(main())