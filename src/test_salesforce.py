# test_salesforce.py

import asyncio
from salesforce_client import SalesforceClient


async def main():
    sf = SalesforceClient()

    await sf.authenticate()
    print("Salesforce authentication successful!")

    metadata = await sf.get_case_metadata()
    print("Case metadata:", metadata)

    case = await sf.get_case_record("500XXXXXXXXXXXX")
    print("Case record:", case)


asyncio.run(main())