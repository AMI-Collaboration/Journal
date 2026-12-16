(define (problem bring_towel_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    towel - object
    bathtub - object
    bathroom - object
  )
  (:init
    (at robot2 bathroom)
    (at-location towel bathroom)
    (at-location bathtub bathroom)
    ; Removing (inaction robot2) since actions require (not(inaction ?robot))
  )
  (:goal
    (and
      (at-location towel bathtub)
    )
  )
)