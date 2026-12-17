
import os
import boto3
from dotenv import load_dotenv

load_dotenv()

s3 = boto3.client(
    "s3",
    endpoint_url=os.getenv("COPERNICUS_S3_ENDPOINT"),
    aws_access_key_id=os.getenv("COPERNICUS_ACCESS_KEY"),
    aws_secret_access_key=os.getenv("COPERNICUS_SECRET_KEY"),
    region_name="default"
)


def test_s3_connection():
    response = s3.list_objects_v2(
        Bucket=os.getenv("COPERNICUS_S3_BUCKET"),
        Prefix="Sentinel-1/",
        MaxKeys=5
    )

    return response.get("Contents", [])
