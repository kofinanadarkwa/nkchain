# NKCHAIN FILE SUMMARY
# Purpose: Isolated PostgreSQL test engine and session factory.
# Why this file matters: tests create and drop schema objects, so the test target is validated against the application database before use.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

#this is the test database configuration
"""
test_connection.py doesn't actually run tests.

It configures the database infrastructure that the tests use. 

Pytest, conftest.py, and the individual test files handle the actual testing.

"""
import os #This line retrieves enviroment variables from the operating system

from dotenv import load_dotenv #The job of this is to load variables defined in the .env file into the environment so Python can access them.

from sqlalchemy import create_engine# This line is responsible for managing the connection infrastructure between the application and the database.
from sqlalchemy.engine import make_url # This line takes a database connection URL and turns it into a structured URL object whose individual components I can inspect.
from sqlalchemy.orm import sessionmaker#sessionmaker() creates a factory that produces database sessions instead of manually configuring a new session every time a test needs database access


load_dotenv()# This line searches for the .env file and loads its environment variables.


"""
This retrieves the value of the TEST_DATABASE_URL environment variable.

The retrieved database URL is assigned to the TEST_DATABASE_URL variable.
"""
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

if not TEST_DATABASE_URL:
    raise ValueError("TEST_DATABASE_URL is not configured")


"The below block verifies that the configured database is the test database"
database_name = make_url(TEST_DATABASE_URL).database

if database_name != "nkchain_test":
    raise ValueError("Refusing to connect to a non-test database")

# The schema fixture drops tables. A name check alone is insufficient if
# production and test configuration accidentally point to the same URL.
application_database_url = os.getenv("DATABASE_URL")
if application_database_url:
    application_database = make_url(application_database_url)
    test_database = make_url(TEST_DATABASE_URL)
    if application_database.database == test_database.database:
        raise ValueError("The application and test database names must be different")
    if application_database.render_as_string(hide_password=False) == test_database.render_as_string(hide_password=False):
        raise ValueError("TEST_DATABASE_URL must not point to DATABASE_URL")


test_engine = create_engine(TEST_DATABASE_URL)

"""
This creates the test database engine.

It uses the database URL retrieved in the previous line.

This is where the test database configuration becomes separate from the normal application database configuration.
"""

TestSessionLocal = sessionmaker(
    autocommit = False,
    autoflush = False,
    bind = test_engine#This tells the session factory which engine its sessions should use.
)


"""
The above block of code creates the test database session factory
"""
#this is a seperate engine from the production engine. the code doesn't automatically guarantee that the two engines connect to different databases.


#make_url only parses and structures the database URL.
