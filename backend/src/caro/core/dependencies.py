from typing import Annotated

from fastapi import Depends

from caro.config import Settings, get_settings

SettingsDep = Annotated[Settings, Depends(get_settings)]
