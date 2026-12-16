(define (problem prepare_bathroom_hygiene_needs)
  (:domain robot4)
  (:objects
    robot4 - robot
    soap - object
    towels - object
    hygieneProducts - object
    bathroomSurfaces - object
    cabinet - object
  )
  (:init
    (at robot4 bathroomSurfaces)
    (at-location soap cabinet)
    (hygiene-products-not-available-or-accessible)
    (inaction robot4)
  )
  (:goal
    (and
      (hygiene-products-available-and-accessible)
      (cleaned robot4 bathroomSurfaces)
    )
  )
)