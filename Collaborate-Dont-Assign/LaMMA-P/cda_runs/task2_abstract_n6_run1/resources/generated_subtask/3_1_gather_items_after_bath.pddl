(define (problem gather_items_after_bath)
  (:domain robot6)
  (:objects
    robot6 - robot
    towel - object
    shelf - object
    bedroom - object
    bathroom - object
    rack - object
  )
  (:init
    (at-location towel shelf)
    (at robot6 bedroom)
    (inaction robot6)
  )
  (:goal
    (and
      (at-location towel rack)
      (not (holding robot6 towel))
      (at robot6 bathroom)
    )
  )
)