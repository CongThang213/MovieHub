from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, List

from src.domain.models.film import Film
from src.domain.models.film_cast import FilmCast

if TYPE_CHECKING:
    from src.domain.models.film_promotion import FilmPromotion
    from src.domain.models.film_trailer import FilmTrailer


@dataclass
class FilmDetail:
    film: Film
    genres: List[str] = field(default_factory=list)
    casts: List[FilmCast] = field(default_factory=list)
    trailers: List["FilmTrailer"] = field(default_factory=list)
    showtimes: List[datetime] = field(default_factory=list)
    reviews: List[str] = field(default_factory=list)
    promotions: List["FilmPromotion"] = field(default_factory=list)
