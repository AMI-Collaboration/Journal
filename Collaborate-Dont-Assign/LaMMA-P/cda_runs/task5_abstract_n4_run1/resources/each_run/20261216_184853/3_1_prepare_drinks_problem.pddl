(define (problem prepare_drinks_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    robot3 - robot
    robot4 - robot
    drinks - object
    fridge - object
  )
  (:init
    (at-location drinks fridge)
    (inaction robot1)
    (inaction robot3)
    (inaction robot4)
  )
  (:goal
    (and
      (holding robot1 drinks)
    )
  )
)