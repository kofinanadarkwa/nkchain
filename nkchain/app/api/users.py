#this code creates the User API
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session


from app.database.connection import get_db
from app.models.user import User
from app.schemas.user import UserCreate, UserResponse


router = APIRouter(prefix = "/users", tags = ["Users"])


@router.post("/", response_model = UserResponse)#this adds functionality to create_user
#the route returns only id, username and created_at
def create_user(# This block of code is what allows users to be created
    user_data: UserCreate,
    db: Session = Depends(get_db)#this gives each request its own session

):
    user = User(username = user_data.username)

    db.add(user)
    db.commit()
    db.refresh(user)# this line reloads the row so id and created_at are populated before you return after the commit.

    return user

"""
The below block of code defines an API endpoint that retrieves 
all users registered in NKchain and returns their information to the client.
"""
@router.get("/", response_model = list[UserResponse])#@router.get("/") tells fastapi to execute the function below whenever a client sends a GET request to this route.
def list_users(db: Session = Depends(get_db)):#SQLAlchemy database sessions allow this function to interact with PostgreSQL through SQLAlchemy.
    #Depends(get_db) tells FASTApi to execute the get_db dependency and inject the resulting database session into the function.
    return db.query(User).order_by(User.id.asc()).all()

"""
response_model=list[UserResponse] tells FastAPI what structure the response should follow.

UserResponse is a Pydantic schema defining what information about a user the API should return.

list[...] means the response should contain a list of those user objects.


response_model:

1. Validates the structure of the returned data.
2. Filters out fields that aren't part of the response schema.
3. Converts the returned objects into the appropriate response format.
4. Documents the expected response structure in OpenAPI/Swagger.
5. Describes and validates the outgoing response. It isn't the schema that validates incoming requests.

"""
