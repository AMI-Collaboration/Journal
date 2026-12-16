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
    (inaction robot2)
  )
  (:goal
    (and
      (at-location towel bathtub)
    )
  )
)